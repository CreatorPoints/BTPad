package dev.btplay.companion;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.hardware.display.DisplayManager;
import android.hardware.display.VirtualDisplay;
import android.media.AudioAttributes;
import android.media.AudioFormat;
import android.media.AudioPlaybackCaptureConfiguration;
import android.media.AudioRecord;
import android.media.MediaCodec;
import android.media.MediaCodecInfo;
import android.media.MediaFormat;
import android.media.projection.MediaProjection;
import android.media.projection.MediaProjectionManager;
import android.net.nsd.NsdManager;
import android.net.nsd.NsdServiceInfo;
import android.os.Build;
import android.os.IBinder;
import android.util.DisplayMetrics;
import android.view.Surface;
import android.view.WindowManager;
import java.io.BufferedInputStream;
import java.io.BufferedOutputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.NetworkInterface;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.KeyFactory;
import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.security.MessageDigest;
import java.security.PublicKey;
import java.security.SecureRandom;
import java.security.spec.ECGenParameterSpec;
import java.security.spec.X509EncodedKeySpec;
import java.util.Collections;
import java.util.concurrent.atomic.AtomicBoolean;
import javax.crypto.Cipher;
import javax.crypto.KeyAgreement;
import javax.crypto.Mac;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;

public final class StreamService extends Service {
    public static final String ACTION_START = "dev.btplay.companion.START";
    public static final String ACTION_STOP = "dev.btplay.companion.STOP";
    public static final String ACTION_REGENERATE_CODE = "dev.btplay.companion.REGEN";
    public static final String BROADCAST_STATE = "dev.btplay.companion.STATE";

    public static final String EXTRA_RESULT_CODE = "result_code";
    public static final String EXTRA_DATA = "data";
    public static final String EXTRA_QUALITY = "quality";
    public static final String EXTRA_AUDIO = "audio";
    public static final String EXTRA_CODE = "code";

    private static final String CHANNEL_ID = "btplay_stream_channel";
    private static final int NOTIF_ID = 4101;
    private static final byte FRAME_VIDEO = 1;
    private static final byte FRAME_AUDIO = 2;
    private static final int MAX_AUTH_FAILURES = 5;

    public static volatile boolean isRunning = false;
    public static volatile String currentCode = "------";
    public static volatile String currentAddress = "Wi-Fi: waiting...";
    public static volatile String currentStatus = "Idle";

    private final AtomicBoolean active = new AtomicBoolean(false);
    private final Object writeLock = new Object();
    private final SecureRandom secureRandom = new SecureRandom();

    private MediaProjection projection;
    private VirtualDisplay virtualDisplay;
    private MediaCodec videoCodec;
    private AudioRecord audioRecord;
    private ServerSocket serverSocket;
    private Socket activeClient;
    private DataOutputStream clientOut;
    private SecretKeySpec sessionAesKey;
    private long frameSeq = 0;
    private NsdManager nsdManager;
    private NsdManager.RegistrationListener nsdListener;
    private Thread acceptThread;
    private Thread videoThread;
    private Thread audioThread;

    private int failedAuthAttempts = 0;
    private String qualityPreset = "auto";
    private boolean audioRequested = true;

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent == null) {
            stopSelf();
            return START_NOT_STICKY;
        }
        String action = intent.getAction();
        if (ACTION_STOP.equals(action)) {
            shutdownStream();
            stopSelf();
            return START_NOT_STICKY;
        }
        if (ACTION_REGENERATE_CODE.equals(action)) {
            rotatePairingCode();
            broadcastState();
            return START_STICKY;
        }
        if (ACTION_START.equals(action)) {
            int resultCode = intent.getIntExtra(EXTRA_RESULT_CODE, 0);
            Intent data = Build.VERSION.SDK_INT >= 33
                ? intent.getParcelableExtra(EXTRA_DATA, Intent.class)
                : intent.getParcelableExtra(EXTRA_DATA);
            qualityPreset = intent.getStringExtra(EXTRA_QUALITY);
            if (qualityPreset == null) {
                qualityPreset = "auto";
            }
            audioRequested = intent.getBooleanExtra(EXTRA_AUDIO, true);
            String providedCode = intent.getStringExtra(EXTRA_CODE);
            if (providedCode != null && providedCode.length() == 6) {
                currentCode = providedCode;
            } else {
                rotatePairingCode();
            }
            if (data == null) {
                stopSelf();
                return START_NOT_STICKY;
            }
            startStreaming(resultCode, data);
        }
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        shutdownStream();
        super.onDestroy();
    }

    private void rotatePairingCode() {
        int val = secureRandom.nextInt(1000000);
        currentCode = String.format("%06d", val);
        failedAuthAttempts = 0;
    }

    private void startStreaming(int resultCode, Intent data) {
        shutdownStream();
        createNotificationChannel();
        Notification notif = buildNotification("Waiting for PC connection...");
        if (Build.VERSION.SDK_INT >= 29) {
            startForeground(NOTIF_ID, notif, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION);
        } else {
            startForeground(NOTIF_ID, notif);
        }

        try {
            MediaProjectionManager mpm = (MediaProjectionManager) getSystemService(Context.MEDIA_PROJECTION_SERVICE);
            projection = mpm.getMediaProjection(resultCode, data);
            if (projection == null) {
                throw new IllegalStateException("MediaProjection unavailable");
            }
            projection.registerCallback(new MediaProjection.Callback() {
                @Override
                public void onStop() {
                    shutdownStream();
                    stopSelf();
                }
            }, null);

            serverSocket = new ServerSocket(0);
            serverSocket.setReuseAddress(true);
            int port = serverSocket.getLocalPort();
            String ip = findLocalIpv4();
            currentAddress = (ip != null ? ip : "0.0.0.0") + ":" + port;
            currentStatus = "Waiting for PC (enter code on PC)";
            isRunning = true;
            active.set(true);

            registerNsd(port);
            broadcastState();

            acceptThread = new Thread(this::acceptLoop, "btplay-accept");
            acceptThread.start();
        } catch (Exception exc) {
            currentStatus = "Start error: " + exc.getMessage();
            isRunning = false;
            broadcastState();
            shutdownStream();
            stopSelf();
        }
    }

    private void acceptLoop() {
        while (active.get() && serverSocket != null && !serverSocket.isClosed()) {
            try {
                Socket sock = serverSocket.accept();
                sock.setTcpNoDelay(true);
                handleClient(sock);
            } catch (IOException exc) {
                if (active.get()) {
                    currentStatus = "Listener stopped";
                    broadcastState();
                }
                break;
            }
        }
    }

    private void handleClient(Socket sock) {
        try {
            BufferedInputStream in = new BufferedInputStream(sock.getInputStream());
            DataOutputStream out = new DataOutputStream(new BufferedOutputStream(sock.getOutputStream(), 65536));

            KeyPairGenerator kpg = KeyPairGenerator.getInstance("EC");
            kpg.initialize(new ECGenParameterSpec("secp256r1"), secureRandom);
            KeyPair serverKp = kpg.generateKeyPair();
            byte[] serverPubDer = serverKp.getPublic().getEncoded();

            byte[] serverNonce = new byte[32];
            secureRandom.nextBytes(serverNonce);
            String hello = "BTPLAY2 " + toHex(serverPubDer) + " " + toHex(serverNonce) + "\n";
            out.write(hello.getBytes(StandardCharsets.US_ASCII));
            out.flush();

            String authLine = readAsciiLine(in, 2048);
            if (authLine == null || !authLine.startsWith("AUTH ")) {
                sock.close();
                return;
            }
            String[] parts = authLine.split(" ");
            if (parts.length < 4) {
                sock.close();
                return;
            }
            byte[] clientPubDer = fromHex(parts[1]);
            byte[] clientNonce = fromHex(parts[2]);
            byte[] clientProof = fromHex(parts[3]);
            String clientProfile = parts.length >= 5 ? parts[4] : qualityPreset;
            if (clientPubDer == null || clientNonce == null || clientProof == null || clientNonce.length != 32) {
                sock.close();
                return;
            }

            byte[] expectedProof = computeProof("BTPLAY2-C", currentCode, serverPubDer, clientPubDer, serverNonce, clientNonce);
            if (!MessageDigest.isEqual(expectedProof, clientProof)) {
                failedAuthAttempts++;
                out.write("ERR AUTH\n".getBytes(StandardCharsets.US_ASCII));
                out.flush();
                sock.close();
                if (failedAuthAttempts >= MAX_AUTH_FAILURES) {
                    rotatePairingCode();
                    currentStatus = "Code rotated after failed attempts";
                } else {
                    currentStatus = "Invalid pairing code from PC";
                }
                broadcastState();
                return;
            }

            PublicKey clientPub = KeyFactory.getInstance("EC").generatePublic(new X509EncodedKeySpec(clientPubDer));
            KeyAgreement ka = KeyAgreement.getInstance("ECDH");
            ka.init(serverKp.getPrivate());
            ka.doPhase(clientPub, true);
            byte[] ecdhSecret = ka.generateSecret();

            MessageDigest sha256 = MessageDigest.getInstance("SHA-256");
            sha256.update(ecdhSecret);
            sha256.update(serverNonce);
            sha256.update(clientNonce);
            sha256.update(currentCode.getBytes(StandardCharsets.UTF_8));
            SecretKeySpec derivedKey = new SecretKeySpec(sha256.digest(), "AES");

            failedAuthAttempts = 0;
            byte[] serverProof = computeProof("BTPLAY2-S", currentCode, clientPubDer, serverPubDer, clientNonce, serverNonce);
            boolean canAudio = audioRequested && Build.VERSION.SDK_INT >= 29;
            String okLine = "OK " + toHex(serverProof) + " " + (canAudio ? "1" : "0") + "\n";
            out.write(okLine.getBytes(StandardCharsets.US_ASCII));
            out.flush();

            synchronized (writeLock) {
                closeClientStreams();
                activeClient = sock;
                clientOut = out;
                sessionAesKey = derivedKey;
                frameSeq = 0;
            }

            currentStatus = "Connected & streaming to PC";
            updateNotification("Streaming to PC");
            broadcastState();

            startEncoders(clientProfile, canAudio);

            while (active.get() && sock == activeClient && !sock.isClosed()) {
                int b = in.read();
                if (b == -1) {
                    break;
                }
            }
        } catch (Exception exc) {
            if (active.get()) {
                currentStatus = "Stream ended: " + exc.getMessage();
            }
        } finally {
            stopEncoders();
            synchronized (writeLock) {
                closeClientStreams();
            }
            try {
                sock.close();
            } catch (IOException ignored) {
            }
            if (active.get()) {
                currentStatus = "Waiting for PC (enter code on PC)";
                updateNotification("Waiting for PC connection...");
                broadcastState();
            }
        }
    }

    private void startEncoders(String profile, boolean withAudio) throws IOException {
        stopEncoders();

        WindowManager wm = (WindowManager) getSystemService(Context.WINDOW_SERVICE);
        DisplayMetrics dm = new DisplayMetrics();
        wm.getDefaultDisplay().getRealMetrics(dm);

        int maxDim = 1024;
        int bitRate = 3_000_000;
        int fps = 60;
        if ("5ghz".equalsIgnoreCase(profile)) {
            maxDim = 1600;
            bitRate = 8_000_000;
        }

        int srcW = Math.max(dm.widthPixels, 2);
        int srcH = Math.max(dm.heightPixels, 2);
        int longSide = Math.max(srcW, srcH);
        float scale = longSide > maxDim ? ((float) maxDim / (float) longSide) : 1.0f;
        int width = Math.max(2, ((int) (srcW * scale)) & ~1);
        int height = Math.max(2, ((int) (srcH * scale)) & ~1);

        MediaFormat format = MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, width, height);
        format.setInteger(MediaFormat.KEY_COLOR_FORMAT, MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface);
        format.setInteger(MediaFormat.KEY_BIT_RATE, bitRate);
        format.setInteger(MediaFormat.KEY_FRAME_RATE, fps);
        format.setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 1);

        videoCodec = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_VIDEO_AVC);
        videoCodec.configure(format, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE);
        Surface inputSurface = videoCodec.createInputSurface();
        videoCodec.start();

        virtualDisplay = projection.createVirtualDisplay(
            "BTPlayCompanion",
            width,
            height,
            dm.densityDpi,
            DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,
            inputSurface,
            null,
            null
        );

        videoThread = new Thread(this::videoLoop, "btplay-video");
        videoThread.start();

        if (withAudio && Build.VERSION.SDK_INT >= 29) {
            try {
                AudioPlaybackCaptureConfiguration config = new AudioPlaybackCaptureConfiguration.Builder(projection)
                    .addMatchingUsage(AudioAttributes.USAGE_MEDIA)
                    .addMatchingUsage(AudioAttributes.USAGE_GAME)
                    .build();
                AudioFormat audioFormat = new AudioFormat.Builder()
                    .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                    .setSampleRate(48000)
                    .setChannelMask(AudioFormat.CHANNEL_IN_STEREO)
                    .build();
                int minBuf = AudioRecord.getMinBufferSize(48000, AudioFormat.CHANNEL_IN_STEREO, AudioFormat.ENCODING_PCM_16BIT);
                int bufSize = Math.max(minBuf * 2, 4096);
                audioRecord = new AudioRecord.Builder()
                    .setAudioFormat(audioFormat)
                    .setBufferSizeInBytes(bufSize)
                    .setAudioPlaybackCaptureConfig(config)
                    .build();
                audioRecord.startRecording();
                audioThread = new Thread(this::audioLoop, "btplay-audio");
                audioThread.start();
            } catch (Exception ignored) {
                audioRecord = null;
            }
        }
    }

    private void videoLoop() {
        MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
        while (active.get() && videoCodec != null) {
            try {
                int idx = videoCodec.dequeueOutputBuffer(info, 25_000);
                if (idx >= 0) {
                    ByteBuffer buf = videoCodec.getOutputBuffer(idx);
                    if (buf != null && info.size > 0) {
                        byte[] plain = new byte[1 + info.size];
                        plain[0] = FRAME_VIDEO;
                        buf.position(info.offset);
                        buf.limit(info.offset + info.size);
                        buf.get(plain, 1, info.size);
                        sendEncryptedFrame(plain);
                    }
                    videoCodec.releaseOutputBuffer(idx, false);
                }
            } catch (Exception exc) {
                break;
            }
        }
    }

    private void audioLoop() {
        byte[] buf = new byte[3840];
        while (active.get() && audioRecord != null) {
            try {
                int read = audioRecord.read(buf, 0, buf.length);
                if (read > 0) {
                    byte[] plain = new byte[1 + read];
                    plain[0] = FRAME_AUDIO;
                    System.arraycopy(buf, 0, plain, 1, read);
                    sendEncryptedFrame(plain);
                }
            } catch (Exception exc) {
                break;
            }
        }
    }

    private void sendEncryptedFrame(byte[] plain) throws Exception {
        synchronized (writeLock) {
            if (clientOut == null || sessionAesKey == null) {
                return;
            }
            byte[] nonce = new byte[12];
            ByteBuffer.wrap(nonce).putInt(0).putLong(frameSeq++);
            Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.ENCRYPT_MODE, sessionAesKey, new GCMParameterSpec(128, nonce));
            cipher.updateAAD(nonce);
            byte[] ciphertext = cipher.doFinal(plain);
            clientOut.writeInt(ciphertext.length);
            clientOut.write(nonce);
            clientOut.write(ciphertext);
            clientOut.flush();
        }
    }

    private void stopEncoders() {
        if (videoThread != null) {
            videoThread.interrupt();
            videoThread = null;
        }
        if (audioThread != null) {
            audioThread.interrupt();
            audioThread = null;
        }
        if (virtualDisplay != null) {
            virtualDisplay.release();
            virtualDisplay = null;
        }
        if (videoCodec != null) {
            try {
                videoCodec.stop();
                videoCodec.release();
            } catch (Exception ignored) {
            }
            videoCodec = null;
        }
        if (audioRecord != null) {
            try {
                audioRecord.stop();
                audioRecord.release();
            } catch (Exception ignored) {
            }
            audioRecord = null;
        }
    }

    private void closeClientStreams() {
        sessionAesKey = null;
        frameSeq = 0;
        if (clientOut != null) {
            try {
                clientOut.close();
            } catch (IOException ignored) {
            }
            clientOut = null;
        }
        if (activeClient != null) {
            try {
                activeClient.close();
            } catch (IOException ignored) {
            }
            activeClient = null;
        }
    }

    private void shutdownStream() {
        active.set(false);
        isRunning = false;
        unregisterNsd();
        stopEncoders();
        synchronized (writeLock) {
            closeClientStreams();
        }
        if (serverSocket != null) {
            try {
                serverSocket.close();
            } catch (IOException ignored) {
            }
            serverSocket = null;
        }
        if (projection != null) {
            try {
                projection.stop();
            } catch (Exception ignored) {
            }
            projection = null;
        }
        currentStatus = "Idle";
        broadcastState();
    }

    private void registerNsd(int port) {
        unregisterNsd();
        try {
            nsdManager = (NsdManager) getSystemService(Context.NSD_SERVICE);
            NsdServiceInfo info = new NsdServiceInfo();
            info.setServiceName("BTPlay-" + Build.MODEL);
            info.setServiceType("_btplay._tcp.");
            info.setPort(port);
            nsdListener = new NsdManager.RegistrationListener() {
                @Override
                public void onServiceRegistered(NsdServiceInfo serviceInfo) {
                }

                @Override
                public void onRegistrationFailed(NsdServiceInfo serviceInfo, int errorCode) {
                }

                @Override
                public void onServiceUnregistered(NsdServiceInfo serviceInfo) {
                }

                @Override
                public void onUnregistrationFailed(NsdServiceInfo serviceInfo, int errorCode) {
                }
            };
            nsdManager.registerService(info, NsdManager.PROTOCOL_DNS_SD, nsdListener);
        } catch (Exception ignored) {
        }
    }

    private void unregisterNsd() {
        if (nsdManager != null && nsdListener != null) {
            try {
                nsdManager.unregisterService(nsdListener);
            } catch (Exception ignored) {
            }
        }
        nsdListener = null;
    }

    private void broadcastState() {
        Intent intent = new Intent(BROADCAST_STATE);
        intent.setPackage(getPackageName());
        sendBroadcast(intent);
    }

    private void createNotificationChannel() {
        NotificationManager nm = (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
        if (nm.getNotificationChannel(CHANNEL_ID) == null) {
            NotificationChannel ch = new NotificationChannel(
                CHANNEL_ID,
                "BTPlay Companion Stream",
                NotificationManager.IMPORTANCE_LOW
            );
            nm.createNotificationChannel(ch);
        }
    }

    private Notification buildNotification(String text) {
        Intent openIntent = new Intent(this, MainActivity.class);
        PendingIntent pi = PendingIntent.getActivity(
            this,
            0,
            openIntent,
            PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT
        );
        return new Notification.Builder(this, CHANNEL_ID)
            .setContentTitle("BTPlay Companion")
            .setContentText(text)
            .setSmallIcon(R.mipmap.ic_launcher)
            .setContentIntent(pi)
            .setOngoing(true)
            .build();
    }

    private void updateNotification(String text) {
        NotificationManager nm = (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
        nm.notify(NOTIF_ID, buildNotification(text));
    }

    private static byte[] computeProof(
        String domain,
        String code,
        byte[] keyA,
        byte[] keyB,
        byte[] nonceA,
        byte[] nonceB
    ) throws Exception {
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(code.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
        mac.update(domain.getBytes(StandardCharsets.US_ASCII));
        mac.update(keyA);
        mac.update(keyB);
        mac.update(nonceA);
        mac.update(nonceB);
        return mac.doFinal();
    }

    private static String readAsciiLine(BufferedInputStream in, int maxLen) throws IOException {
        byte[] buf = new byte[maxLen];
        int pos = 0;
        while (pos < maxLen) {
            int b = in.read();
            if (b == -1) {
                return null;
            }
            if (b == '\n') {
                return new String(buf, 0, pos, StandardCharsets.US_ASCII).trim();
            }
            if (b != '\r') {
                buf[pos++] = (byte) b;
            }
        }
        return null;
    }

    private static String findLocalIpv4() {
        try {
            for (NetworkInterface nif : Collections.list(NetworkInterface.getNetworkInterfaces())) {
                if (!nif.isUp() || nif.isLoopback()) {
                    continue;
                }
                for (InetAddress addr : Collections.list(nif.getInetAddresses())) {
                    if (addr instanceof Inet4Address && !addr.isLoopbackAddress()) {
                        return addr.getHostAddress();
                    }
                }
            }
        } catch (Exception ignored) {
        }
        return null;
    }

    private static String toHex(byte[] data) {
        StringBuilder sb = new StringBuilder(data.length * 2);
        for (byte b : data) {
            sb.append(String.format("%02x", b & 0xFF));
        }
        return sb.toString();
    }

    private static byte[] fromHex(String hex) {
        if (hex == null || (hex.length() % 2) != 0) {
            return null;
        }
        byte[] out = new byte[hex.length() / 2];
        for (int i = 0; i < out.length; i++) {
            int hi = Character.digit(hex.charAt(i * 2), 16);
            int lo = Character.digit(hex.charAt(i * 2 + 1), 16);
            if (hi < 0 || lo < 0) {
                return null;
            }
            out[i] = (byte) ((hi << 4) | lo);
        }
        return out;
    }
}
