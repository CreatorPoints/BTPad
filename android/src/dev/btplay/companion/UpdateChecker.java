package dev.btplay.companion;

import android.content.Context;
import java.io.BufferedInputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import org.json.JSONArray;
import org.json.JSONObject;

public final class UpdateChecker {
    private static final String LATEST_RELEASE_API = "https://api.github.com/repos/CreatorPoints/BTPlay/releases/latest";
    private static final String ALLOWED_URL_PREFIX = "https://github.com/CreatorPoints/BTPlay/releases/download/";
    private static final String APK_ASSET_NAME = "btplay-companion.apk";

    public static final class UpdateInfo {
        public final String version;
        public final String downloadUrl;

        public UpdateInfo(String version, String downloadUrl) {
            this.version = version;
            this.downloadUrl = downloadUrl;
        }
    }

    public static UpdateInfo checkForUpdate(String currentVersion) throws Exception {
        HttpURLConnection conn = (HttpURLConnection) new URL(LATEST_RELEASE_API).openConnection();
        conn.setConnectTimeout(8000);
        conn.setReadTimeout(8000);
        conn.setRequestProperty("Accept", "application/vnd.github+json");
        conn.setRequestProperty("User-Agent", "BTPlay-Companion");
        try {
            if (conn.getResponseCode() != 200) {
                return null;
            }
            byte[] raw = readAllBytes(conn.getInputStream());
            JSONObject obj = new JSONObject(new String(raw, StandardCharsets.UTF_8));
            String tag = obj.optString("tag_name", "").trim();
            if (!isNewerVersion(tag, currentVersion)) {
                return null;
            }
            JSONArray assets = obj.optJSONArray("assets");
            if (assets == null) {
                return null;
            }
            for (int i = 0; i < assets.length(); i++) {
                JSONObject asset = assets.getJSONObject(i);
                if (APK_ASSET_NAME.equals(asset.optString("name"))) {
                    String dlUrl = asset.optString("browser_download_url", "");
                    if (dlUrl.startsWith(ALLOWED_URL_PREFIX)) {
                        return new UpdateInfo(tag, dlUrl);
                    }
                }
            }
            return null;
        } finally {
            conn.disconnect();
        }
    }

    public static File downloadUpdate(Context context, String downloadUrl) throws Exception {
        if (downloadUrl == null || !downloadUrl.startsWith(ALLOWED_URL_PREFIX)) {
            throw new SecurityException("Untrusted update download URL");
        }
        File tmpFile = new File(context.getCacheDir(), "update.apk.tmp");
        File outFile = new File(context.getCacheDir(), "update.apk");

        HttpURLConnection conn = (HttpURLConnection) new URL(downloadUrl).openConnection();
        conn.setInstanceFollowRedirects(true);
        conn.setConnectTimeout(15000);
        conn.setReadTimeout(30000);
        conn.setRequestProperty("User-Agent", "BTPlay-Companion");
        try {
            if (conn.getResponseCode() != 200) {
                throw new IllegalStateException("Download failed: HTTP " + conn.getResponseCode());
            }
            try (InputStream in = new BufferedInputStream(conn.getInputStream());
                 FileOutputStream out = new FileOutputStream(tmpFile)) {
                byte[] buf = new byte[16384];
                int n;
                while ((n = in.read(buf)) != -1) {
                    out.write(buf, 0, n);
                }
            }
            if (outFile.exists()) {
                outFile.delete();
            }
            if (!tmpFile.renameTo(outFile)) {
                throw new IllegalStateException("Failed to stage update APK");
            }
            return outFile;
        } finally {
            conn.disconnect();
        }
    }

    public static boolean isNewerVersion(String remoteTag, String localVersion) {
        int[] remote = parseSemver(remoteTag);
        int[] local = parseSemver(localVersion);
        for (int i = 0; i < 3; i++) {
            if (remote[i] > local[i]) {
                return true;
            }
            if (remote[i] < local[i]) {
                return false;
            }
        }
        return false;
    }

    private static int[] parseSemver(String raw) {
        int[] parts = new int[]{0, 0, 0};
        if (raw == null) {
            return parts;
        }
        String clean = raw.trim();
        if (clean.startsWith("v") || clean.startsWith("V")) {
            clean = clean.substring(1);
        }
        String[] tokens = clean.split("\\.");
        for (int i = 0; i < Math.min(tokens.length, 3); i++) {
            String digits = tokens[i].replaceAll("[^0-9].*$", "");
            if (!digits.isEmpty()) {
                parts[i] = Integer.parseInt(digits);
            }
        }
        return parts;
    }

    private static byte[] readAllBytes(InputStream in) throws Exception {
        ByteArrayOutputStream baos = new ByteArrayOutputStream();
        byte[] buf = new byte[4096];
        int n;
        while ((n = in.read(buf)) != -1) {
            baos.write(buf, 0, n);
        }
        return baos.toByteArray();
    }
}
