package dev.btplay.companion;

import android.Manifest;
import android.app.Activity;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothProfile;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageManager;
import android.media.projection.MediaProjectionManager;
import android.os.Build;
import android.os.Bundle;
import android.provider.Settings;
import android.view.WindowManager;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.Spinner;
import android.widget.TextView;
import java.security.SecureRandom;
import java.util.ArrayList;
import java.util.List;

public final class MainActivity extends Activity {
    private static final int REQ_MEDIA_PROJECTION = 1001;
    private static final int REQ_PERMISSIONS = 1002;

    private TextView statusText;
    private TextView codeText;
    private TextView addressText;
    private TextView btStatusText;
    private Spinner qualitySpinner;
    private CheckBox audioCheck;
    private Button toggleStreamBtn;

    private final SecureRandom random = new SecureRandom();
    private String pendingCode;

    private final BroadcastReceiver stateReceiver = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            refreshUi();
        }
    };

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);

        statusText = findViewById(R.id.statusText);
        codeText = findViewById(R.id.codeText);
        addressText = findViewById(R.id.addressText);
        btStatusText = findViewById(R.id.btStatusText);
        qualitySpinner = findViewById(R.id.qualitySpinner);
        audioCheck = findViewById(R.id.audioCheck);
        toggleStreamBtn = findViewById(R.id.toggleStreamBtn);

        Button newCodeBtn = findViewById(R.id.newCodeBtn);
        Button btSettingsBtn = findViewById(R.id.btSettingsBtn);

        ArrayAdapter<String> adapter = new ArrayAdapter<>(
            this,
            android.R.layout.simple_spinner_dropdown_item,
            new String[]{
                "Auto (Best for Wi-Fi)",
                "2.4 GHz Smooth (1024p 3M)",
                "5 GHz Sharp (1600p 8M)"
            }
        );
        qualitySpinner.setAdapter(adapter);

        pendingCode = String.format("%06d", random.nextInt(1000000));

        newCodeBtn.setOnClickListener(v -> {
            if (StreamService.isRunning) {
                Intent i = new Intent(this, StreamService.class);
                i.setAction(StreamService.ACTION_REGENERATE_CODE);
                startService(i);
            } else {
                pendingCode = String.format("%06d", random.nextInt(1000000));
                refreshUi();
            }
        });

        toggleStreamBtn.setOnClickListener(v -> {
            if (StreamService.isRunning) {
                Intent i = new Intent(this, StreamService.class);
                i.setAction(StreamService.ACTION_STOP);
                startService(i);
            } else {
                requestPermissionsAndStart();
            }
        });

        btSettingsBtn.setOnClickListener(v -> startActivity(new Intent(Settings.ACTION_BLUETOOTH_SETTINGS)));
        refreshUi();
    }

    @Override
    protected void onResume() {
        super.onResume();
        IntentFilter filter = new IntentFilter(StreamService.BROADCAST_STATE);
        if (Build.VERSION.SDK_INT >= 33) {
            registerReceiver(stateReceiver, filter, Context.RECEIVER_NOT_EXPORTED);
        } else {
            registerReceiver(stateReceiver, filter);
        }
        refreshUi();
    }

    @Override
    protected void onPause() {
        try {
            unregisterReceiver(stateReceiver);
        } catch (IllegalArgumentException ignored) {
        }
        super.onPause();
    }

    private void requestPermissionsAndStart() {
        List<String> needed = new ArrayList<>();
        if (audioCheck.isChecked() && checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            needed.add(Manifest.permission.RECORD_AUDIO);
        }
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            needed.add(Manifest.permission.POST_NOTIFICATIONS);
        }
        if (!needed.isEmpty()) {
            requestPermissions(needed.toArray(new String[0]), REQ_PERMISSIONS);
            return;
        }
        launchScreenCapturePrompt();
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        if (requestCode == REQ_PERMISSIONS) {
            launchScreenCapturePrompt();
        }
    }

    private void launchScreenCapturePrompt() {
        MediaProjectionManager mpm = (MediaProjectionManager) getSystemService(Context.MEDIA_PROJECTION_SERVICE);
        startActivityForResult(mpm.createScreenCaptureIntent(), REQ_MEDIA_PROJECTION);
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        if (requestCode == REQ_MEDIA_PROJECTION && resultCode == RESULT_OK && data != null) {
            Intent svc = new Intent(this, StreamService.class);
            svc.setAction(StreamService.ACTION_START);
            svc.putExtra(StreamService.EXTRA_RESULT_CODE, resultCode);
            svc.putExtra(StreamService.EXTRA_DATA, data);
            svc.putExtra(StreamService.EXTRA_QUALITY, selectedQualityKey());
            svc.putExtra(StreamService.EXTRA_AUDIO, audioCheck.isChecked());
            svc.putExtra(StreamService.EXTRA_CODE, pendingCode);
            if (Build.VERSION.SDK_INT >= 26) {
                startForegroundService(svc);
            } else {
                startService(svc);
            }
        }
    }

    private String selectedQualityKey() {
        int pos = qualitySpinner.getSelectedItemPosition();
        if (pos == 1) {
            return "24ghz";
        }
        if (pos == 2) {
            return "5ghz";
        }
        return "auto";
    }

    private void refreshUi() {
        if (StreamService.isRunning) {
            codeText.setText(StreamService.currentCode);
            addressText.setText("Wi-Fi: " + StreamService.currentAddress);
            statusText.setText(StreamService.currentStatus);
            toggleStreamBtn.setText("Stop Companion Stream");
        } else {
            codeText.setText(pendingCode);
            addressText.setText("Wi-Fi: tap Start to open listener");
            statusText.setText("Ready. Tap Start, then enter code on BTPlay PC.");
            toggleStreamBtn.setText("Start Companion Stream");
        }
        refreshBluetoothHint();
    }

    private void refreshBluetoothHint() {
        try {
            BluetoothAdapter adapter = BluetoothAdapter.getDefaultAdapter();
            if (adapter == null || !adapter.isEnabled()) {
                btStatusText.setText("Bluetooth is OFF — turn it on and connect to BTPlay.");
                return;
            }
            int hidState = adapter.getProfileConnectionState(4);
            if (hidState == BluetoothProfile.STATE_CONNECTED) {
                btStatusText.setText("Bluetooth HID: Connected and ready!");
            } else {
                btStatusText.setText("Bluetooth HID: Not connected yet — tap Pair / Connect above.");
            }
        } catch (SecurityException exc) {
            btStatusText.setText("Bluetooth HID: Tap Pair / Connect to pair with BTPlay PC.");
        }
    }
}
