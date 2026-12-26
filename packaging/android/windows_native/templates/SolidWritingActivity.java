package io.github.berkaygediz.solidwriting;

import android.content.Intent;
import android.database.Cursor;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.OpenableColumns;
import android.system.Os;
import android.util.Log;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.MimeTypeMap;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONObject;
import org.qtproject.qt.android.bindings.QtActivity;

import java.io.BufferedInputStream;
import java.io.BufferedReader;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

public class SolidWritingActivity extends QtActivity {
    private static final String TAG = "SolidWritingActivity";
    private static final long MAX_STAGED_BYTES = 64L * 1024L * 1024L;
    private static final int MAX_STAGED_NAME_LENGTH = 180;
    private static final int MAX_MESHRANIUM_URL_LENGTH = 256 * 1024;
    private static final String MESHRANIUM_HOST = "solidwriting";
    private static final Set<String> SUPPORTED_DOCUMENT_EXTENSIONS = new HashSet<>(Arrays.asList(
            ".docx", ".docm", ".odt", ".ott", ".fodt", ".doc", ".rtf", ".md",
            ".markdown", ".html", ".htm", ".txt"));
    private static final Set<String> MESHRANIUM_ACTIONS = new HashSet<>(Arrays.asList(
            "documentize", "share_word_to_solidwriting"));
    private static volatile SolidWritingActivity activeActivity;
    private final Handler splashHandler = new Handler(Looper.getMainLooper());
    private View splashOverlay;
    private Runnable splashPollTask;
    private long splashStartMs;

    @Override
    public void onCreate(Bundle savedInstanceState) {
        activeActivity = this;
        try {
            preparePythonBundle();
            clearUiReadyFlag();
            exportIntentEnv(getIntent(), false);
        } catch (Throwable t) {
            Log.e(TAG, "Failed preparing SolidWriting Android runtime", t);
        }
        super.onCreate(savedInstanceState);
        showNativeSplashOverlay();
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        try {
            exportIntentEnv(intent, true);
        } catch (Throwable t) {
            Log.e(TAG, "Failed handling new intent", t);
        }
    }

    @Override
    public void onActivityResult(int requestCode, int resultCode, Intent data) {
        if (resultCode == RESULT_OK && data != null) {
            Uri uri = data.getData();
            if (uri != null) {
                takePersistablePermission(uri, data.getFlags());
                rememberContentUriName(uri);
            }
        }
        super.onActivityResult(requestCode, resultCode, data);
    }

    private void takePersistablePermission(Uri uri, int flags) {
        if (uri == null || !"content".equalsIgnoreCase(uri.getScheme())) {
            return;
        }
        if ((flags & Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION) == 0) {
            return;
        }
        int takeFlags = flags & (Intent.FLAG_GRANT_READ_URI_PERMISSION
                | Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
        if (takeFlags == 0) {
            takeFlags = Intent.FLAG_GRANT_READ_URI_PERMISSION;
        }
        try {
            getContentResolver().takePersistableUriPermission(uri, takeFlags);
        } catch (SecurityException | IllegalArgumentException e) {
            Log.w(TAG, "Persistable URI permission not granted for " + uri, e);
        }
    }

    @Override
    protected void onDestroy() {
        if (activeActivity == this) {
            activeActivity = null;
        }
        if (splashPollTask != null) {
            splashHandler.removeCallbacks(splashPollTask);
        }
        super.onDestroy();
    }

    /**
     * Moves the current task to the Android background without finishing the
     * activity or discarding the live editor state. Called from Python via
     * PyJNIus by the mobile Minimize / background action.
     */
    public static boolean moveTaskToBackground() {
        SolidWritingActivity activity = activeActivity;
        if (activity == null || activity.isFinishing() || activity.isDestroyed()) {
            return false;
        }
        return activity.moveTaskToBack(true);
    }

    private void clearUiReadyFlag() {
        File flag = new File(new File(getFilesDir(), "pybundle"), "ui_ready.flag");
        if (flag.exists()) {
            flag.delete();
        }
    }

    private void showNativeSplashOverlay() {
        try {
            ViewGroup decor = (ViewGroup) getWindow().getDecorView();
            float density = getResources().getDisplayMetrics().density;

            FrameLayout root = new FrameLayout(this);
            root.setBackgroundColor(Color.parseColor("#181A1F"));
            root.setClickable(true);

            LinearLayout col = new LinearLayout(this);
            col.setOrientation(LinearLayout.VERTICAL);
            col.setGravity(Gravity.CENTER_HORIZONTAL);

            ImageView icon = new ImageView(this);
            icon.setImageResource(getApplicationInfo().icon);
            int iconPx = Math.round(84 * density);
            col.addView(icon, new LinearLayout.LayoutParams(iconPx, iconPx));

            TextView title = new TextView(this);
            title.setText("SolidWriting");
            title.setTextColor(Color.parseColor("#F3F4F6"));
            title.setTextSize(24f);
            title.setGravity(Gravity.CENTER);
            LinearLayout.LayoutParams titleLp = new LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            titleLp.topMargin = Math.round(16 * density);
            col.addView(title, titleLp);

            ProgressBar spinner = new ProgressBar(this);
            spinner.setIndeterminate(true);
            LinearLayout.LayoutParams spinLp = new LinearLayout.LayoutParams(
                    Math.round(32 * density), Math.round(32 * density));
            spinLp.topMargin = Math.round(22 * density);
            col.addView(spinner, spinLp);

            FrameLayout.LayoutParams colLp = new FrameLayout.LayoutParams(
                    ViewGroup.LayoutParams.WRAP_CONTENT,
                    ViewGroup.LayoutParams.WRAP_CONTENT,
                    Gravity.CENTER);
            root.addView(col, colLp);
            decor.addView(root, new FrameLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
            root.setElevation(100f * density);
            root.bringToFront();

            splashOverlay = root;
            splashStartMs = System.currentTimeMillis();
            final File flag = new File(new File(getFilesDir(), "pybundle"), "ui_ready.flag");
            splashPollTask = new Runnable() {
                @Override
                public void run() {
                    long elapsed = System.currentTimeMillis() - splashStartMs;
                    if (flag.exists() || elapsed >= 15000L) {
                        dismissNativeSplashOverlay();
                    } else {
                        splashHandler.postDelayed(this, 40L);
                    }
                }
            };
            splashHandler.postDelayed(splashPollTask, 40L);
        } catch (Throwable t) {
            Log.w(TAG, "Splash overlay init skipped", t);
        }
    }

    private void dismissNativeSplashOverlay() {
        final View overlay = splashOverlay;
        if (overlay == null) {
            return;
        }
        splashOverlay = null;
        overlay.animate().alpha(0f).setDuration(140L).withEndAction(() -> {
            ViewGroup parent = (ViewGroup) overlay.getParent();
            if (parent != null) {
                parent.removeView(overlay);
            }
        }).start();
    }

    private void preparePythonBundle() throws Exception {
        File bundleRoot = new File(getFilesDir(), "pybundle");
        File stampFile = new File(bundleRoot, "build_stamp.txt");
        String expectedStamp = readAssetText("build_stamp.txt").trim();
        String existingStamp = stampFile.exists() ? readFileText(stampFile).trim() : "";

        File appDir = new File(bundleRoot, "app");
        File siteDir = new File(bundleRoot, "site");
        File stdlibDir = new File(bundleRoot, "stdlib");
        File bootstrapPy = new File(bundleRoot, "bootstrap_android.py");
        File extManifest = new File(bundleRoot, "ext_manifest.json");

        if (!expectedStamp.equals(existingStamp) || !bootstrapPy.exists() || !appDir.exists() || !stdlibDir.exists()) {
            Log.i(TAG, "Unpacking Python bundle stamp=" + expectedStamp);
            deleteRecursive(bundleRoot);
            if (!bundleRoot.mkdirs() && !bundleRoot.isDirectory()) {
                throw new IOException("Cannot create bundleRoot: " + bundleRoot);
            }
            copyAssetToFile("bootstrap_android.py", bootstrapPy);
            copyAssetToFile("ext_manifest.json", extManifest);
            unzipAsset("python_stdlib.zip", stdlibDir);
            unzipAsset("pyside_py.zip", siteDir);
            unzipAsset("solidwriting_app.zip", appDir);
            try (FileOutputStream fos = new FileOutputStream(stampFile)) {
                fos.write(expectedStamp.getBytes(StandardCharsets.UTF_8));
            }
        }

        String nativeLibDir = getApplicationInfo().nativeLibraryDir;
        String pythonPath = appDir.getAbsolutePath()
                + ":" + siteDir.getAbsolutePath()
                + ":" + stdlibDir.getAbsolutePath();

        Os.setenv("HOME", getFilesDir().getAbsolutePath(), true);
        Os.setenv("TMPDIR", getCacheDir().getAbsolutePath(), true);
        Os.setenv("SOLIDWRITING_BUNDLE_DIR", bundleRoot.getAbsolutePath(), true);
        Os.setenv("SOLIDWRITING_NATIVE_LIB_DIR", nativeLibDir, true);
        Os.setenv("PYTHONHOME", bundleRoot.getAbsolutePath(), true);
        Os.setenv("PYTHONPATH", pythonPath, true);
        Os.setenv("PYTHONUTF8", "1", true);
        Os.setenv("ANDROID_ARGUMENT", getFilesDir().getAbsolutePath(), true);
        Os.setenv("ANDROID_ROOT", "/system", true);
        Os.setenv("QT_QPA_PLATFORM", "android", true);
        File openedDir = new File(getCacheDir(), "opened");
        if (!openedDir.exists()) {
            openedDir.mkdirs();
        }
        Os.setenv("SOLIDWRITING_STAGED_INTENT_DIR", openedDir.getAbsolutePath(), true);
        Os.setenv(
                "SOLIDWRITING_CONTENT_URI_NAMES",
                new File(getFilesDir(), "content_uri_names.json").getAbsolutePath(),
                true);
    }

    private void exportIntentEnv(Intent intent, boolean writeHotQueue) {
        if (intent == null) {
            return;
        }
        try {
            Os.setenv("SOLIDWRITING_INTENT_ERROR", "", true);
            String action = intent.getAction();
            String resolvedUrl = "";
            String resolvedPath = "";
            if (action != null) {
                Os.setenv("SOLIDWRITING_INTENT_ACTION", action, true);
            }
            Uri data = intent.getData();
            if (data == null) {
                Uri stream = getStreamExtra(intent);
                if (stream != null) {
                    data = stream;
                }
            }
            if (data != null) {
                takePersistablePermission(data, intent.getFlags());
                String scheme = data.getScheme();
                if ("meshranium".equalsIgnoreCase(scheme)) {
                    String error = validateMeshraniumUri(data);
                    if (error != null) {
                        rejectIntent(error, action, writeHotQueue);
                        return;
                    }
                    resolvedUrl = data.toString();
                    Os.setenv("SOLIDWRITING_INTENT_URL", resolvedUrl, true);
                } else if ("content".equalsIgnoreCase(scheme)) {
                    File staged;
                    try {
                        staged = stageContentUri(data);
                    } catch (IOException | RuntimeException error) {
                        String message = error.getMessage();
                        rejectIntent(message != null && !message.isEmpty()
                                ? message : "Unable to open the shared document.",
                                action, writeHotQueue);
                        return;
                    }
                    resolvedPath = staged.getAbsolutePath();
                    Os.setenv("SOLIDWRITING_OPEN_PATH", resolvedPath, true);
                } else if ("file".equalsIgnoreCase(scheme)) {
                    rejectIntent(
                            "Local file:// links are not accepted. Open documents from the "
                            + "file picker or a content provider.",
                            action, writeHotQueue);
                    return;
                } else {
                    rejectIntent("Unsupported link type.", action, writeHotQueue);
                    return;
                }
            }
            String sharedText = intent.getStringExtra(Intent.EXTRA_TEXT);
            if (sharedText != null && !sharedText.isEmpty()) {
                Os.setenv("SOLIDWRITING_SHARED_TEXT", sharedText, true);
            }
            if (writeHotQueue
                    && (!resolvedUrl.isEmpty() || !resolvedPath.isEmpty()
                    || (sharedText != null && !sharedText.isEmpty()))) {
                JSONObject payload = new JSONObject();
                payload.put("action", action != null ? action : Intent.ACTION_VIEW);
                if (!resolvedUrl.isEmpty()) payload.put("url", resolvedUrl);
                if (!resolvedPath.isEmpty()) payload.put("path", resolvedPath);
                if (sharedText != null && !sharedText.isEmpty()) payload.put("text", sharedText);
                writePendingIntent(payload);
            }
        } catch (Throwable t) {
            Log.w(TAG, "Intent env export warning", t);
        }
    }

    @SuppressWarnings("deprecation")
    private static Uri getStreamExtra(Intent intent) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            return intent.getParcelableExtra(Intent.EXTRA_STREAM, Uri.class);
        }
        return intent.getParcelableExtra(Intent.EXTRA_STREAM);
    }

    private void rejectIntent(String message, String action, boolean writeHotQueue) {
        Log.w(TAG, "Rejected Android intent: " + message);
        try {
            Os.setenv("SOLIDWRITING_INTENT_ERROR", message, true);
        } catch (Throwable ignored) {
        }
        try {
            Toast.makeText(getApplicationContext(), message, Toast.LENGTH_LONG).show();
        } catch (Throwable ignored) {
        }
        if (writeHotQueue) {
            try {
                JSONObject payload = new JSONObject();
                payload.put("action", action != null ? action : Intent.ACTION_VIEW);
                payload.put("error", message);
                writePendingIntent(payload);
            } catch (Throwable t) {
                Log.w(TAG, "Unable to queue rejected intent", t);
            }
        }
    }

    private void writePendingIntent(JSONObject payload) throws Exception {
        File bundleRoot = new File(getFilesDir(), "pybundle");
        if (!bundleRoot.exists()) {
            bundleRoot.mkdirs();
        }
        File tmp = new File(bundleRoot, "pending_intent.json.tmp");
        File dest = new File(bundleRoot, "pending_intent.json");
        try (FileOutputStream fos = new FileOutputStream(tmp)) {
            fos.write(payload.toString().getBytes(StandardCharsets.UTF_8));
        }
        if (!tmp.renameTo(dest)) {
            if (dest.exists()) {
                dest.delete();
            }
            if (!tmp.renameTo(dest)) {
                throw new IOException("Unable to replace pending_intent.json");
            }
        }
    }

    private String validateMeshraniumUri(Uri uri) {
        if (uri == null || !"meshranium".equalsIgnoreCase(uri.getScheme())) {
            return "Only meshranium:// links are supported.";
        }
        if (uri.getUserInfo() != null || uri.getPort() != -1) {
            return "Meshranium link authority is invalid.";
        }
        String host = uri.getHost();
        if (host == null || !MESHRANIUM_HOST.equalsIgnoreCase(host)) {
            return "Unsupported Meshranium link host.";
        }
        if (uri.getFragment() != null) {
            return "Meshranium links cannot contain fragments.";
        }
        List<String> segments = uri.getPathSegments();
        if (segments == null || segments.size() != 1) {
            return "Meshranium link must target a single action.";
        }
        String action = segments.get(0);
        if (!MESHRANIUM_ACTIONS.contains(action)) {
            return "Unsupported Meshranium action: " + action;
        }
        String rawQuery = uri.getQuery();
        if (rawQuery == null || rawQuery.indexOf('&') >= 0) {
            return "Meshranium links must contain only the protocol d= or request_id= parameter.";
        }
        if (rawQuery.startsWith("d=")) {
            String token = rawQuery.substring(2);
            if (token.isEmpty() || token.length() > MAX_MESHRANIUM_URL_LENGTH) {
                return "Meshranium link envelope is missing or too large.";
            }
            if (!token.matches("[A-Za-z0-9_-]+={0,2}")) {
                return "Meshranium link envelope is invalid.";
            }
        } else if (rawQuery.startsWith("request_id=")) {
            String requestId = rawQuery.substring("request_id=".length());
            if (!requestId.matches("[A-Za-z0-9_-]{1,128}")) {
                return "Meshranium link request_id is invalid.";
            }
        } else {
            return "Meshranium links must contain only the protocol d= or request_id= parameter.";
        }
        if (uri.toString().length() > MAX_MESHRANIUM_URL_LENGTH) {
            return "Meshranium link is too large.";
        }
        return null;
    }

    private File stageContentUri(Uri uri) throws IOException {
        if (uri == null || !"content".equalsIgnoreCase(uri.getScheme())) {
            throw new IOException("Only content:// document links are accepted.");
        }
        String name = safeStagedName(uri);
        long reported = queryReportedSize(uri);
        if (reported > MAX_STAGED_BYTES) {
            throw new IOException("The selected document is too large (maximum 64 MB).");
        }
        File openedDir = new File(getCacheDir(), "opened");
        if (!openedDir.exists() && !openedDir.mkdirs()) {
            throw new IOException("Unable to prepare the document cache directory.");
        }
        File tmp = File.createTempFile("incoming-", ".part", openedDir);
        boolean staged = false;
        try {
            long total = 0;
            try (InputStream in = getContentResolver().openInputStream(uri);
                 FileOutputStream out = new FileOutputStream(tmp)) {
                if (in == null) {
                    throw new IOException("Unable to read the shared document.");
                }
                byte[] buf = new byte[16384];
                int n;
                while ((n = in.read(buf)) != -1) {
                    if (n == 0) {
                        continue;
                    }
                    total += n;
                    if (total > MAX_STAGED_BYTES) {
                        throw new IOException(
                                "The selected document is too large (maximum 64 MB).");
                    }
                    out.write(buf, 0, n);
                }
            }
            if (total <= 0) {
                throw new IOException("The selected document is empty.");
            }
            File dest = new File(openedDir, name);
            if (dest.exists() && !dest.delete()) {
                throw new IOException("Unable to replace the staged document.");
            }
            if (!tmp.renameTo(dest)) {
                throw new IOException("Unable to stage the shared document.");
            }
            staged = true;
            return dest;
        } catch (SecurityException e) {
            throw new IOException("Permission denied while reading the shared document.", e);
        } finally {
            if (!staged) {
                tmp.delete();
            }
        }
    }

    private String safeStagedName(Uri uri) throws IOException {
        String name = queryDisplayName(uri);
        if (name == null || name.trim().isEmpty()) {
            name = uri.getLastPathSegment();
        }
        if (name == null) {
            throw new IOException("The shared document has no filename.");
        }
        name = name.replace('\\', '/');
        int slash = name.lastIndexOf('/');
        if (slash >= 0) {
            name = name.substring(slash + 1);
        }
        name = name.replaceAll("[\\p{Cntrl}]", "").trim();
        if (name.isEmpty() || ".".equals(name) || "..".equals(name)) {
            throw new IOException("The shared document has an invalid filename.");
        }
        if (name.length() > MAX_STAGED_NAME_LENGTH) {
            throw new IOException("The shared document filename is too long.");
        }
        String lower = name.toLowerCase(Locale.ROOT);
        int dot = lower.lastIndexOf('.');
        if (dot >= 0) {
            String ext = lower.substring(dot);
            if (!SUPPORTED_DOCUMENT_EXTENSIONS.contains(ext)) {
                throw new IOException("Unsupported document type: " + name);
            }
        } else {
            String ext = extensionForMime(getContentResolver().getType(uri));
            if (ext == null) {
                throw new IOException("Unsupported document type: " + name);
            }
            name = name + ext;
        }
        return name;
    }

    private String extensionForMime(String mime) {
        if (mime == null) {
            return null;
        }
        String lower = mime.trim().toLowerCase(Locale.ROOT);
        switch (lower) {
            case "application/vnd.openxmlformats-officedocument.wordprocessingml.document":
                return ".docx";
            case "application/vnd.ms-word.document.macroenabled.12":
                return ".docm";
            case "application/vnd.oasis.opendocument.text":
                return ".odt";
            case "application/vnd.oasis.opendocument.text-template":
                return ".ott";
            case "application/vnd.oasis.opendocument.text-flat-xml":
                return ".fodt";
            case "application/msword":
                return ".doc";
            case "application/rtf":
            case "text/rtf":
                return ".rtf";
            case "text/markdown":
            case "text/x-markdown":
                return ".md";
            case "text/html":
                return ".html";
            case "text/plain":
                return ".txt";
            default:
                String guessed = MimeTypeMap.getSingleton().getExtensionFromMimeType(lower);
                if (guessed != null) {
                    String dotted = "." + guessed.toLowerCase(Locale.ROOT);
                    if (SUPPORTED_DOCUMENT_EXTENSIONS.contains(dotted)) {
                        return dotted;
                    }
                }
                return null;
        }
    }

    private void rememberContentUriName(Uri uri) {
        if (uri == null) {
            return;
        }
        String name = queryDisplayName(uri);
        if (name == null) {
            return;
        }
        name = name.replace('\\', '/');
        int slash = name.lastIndexOf('/');
        if (slash >= 0) {
            name = name.substring(slash + 1);
        }
        name = name.replaceAll("[\\p{Cntrl}]", "").trim();
        if (name.isEmpty()) {
            return;
        }
        if (name.length() > MAX_STAGED_NAME_LENGTH) {
            name = name.substring(0, MAX_STAGED_NAME_LENGTH);
        }
        File namesFile = new File(getFilesDir(), "content_uri_names.json");
        JSONObject mapping = new JSONObject();
        if (namesFile.exists()) {
            try {
                mapping = new JSONObject(readFileText(namesFile));
            } catch (Throwable ignored) {
                mapping = new JSONObject();
            }
        }
        try {
            mapping.put(uri.toString(), name);
            if (mapping.length() > 128) {
                mapping = new JSONObject();
                mapping.put(uri.toString(), name);
            }
            try (FileOutputStream out = new FileOutputStream(namesFile)) {
                out.write(mapping.toString().getBytes(StandardCharsets.UTF_8));
                out.getFD().sync();
            }
        } catch (Throwable error) {
            Log.w(TAG, "Unable to remember content URI display name", error);
        }
    }

    private String queryDisplayName(Uri uri) {
        try (Cursor cursor = getContentResolver().query(uri, null, null, null, null)) {
            if (cursor != null && cursor.moveToFirst()) {
                int idx = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME);
                if (idx >= 0) {
                    return cursor.getString(idx);
                }
            }
        } catch (Throwable ignored) {
        }
        return uri.getLastPathSegment();
    }

    private long queryReportedSize(Uri uri) {
        try (Cursor cursor = getContentResolver().query(
                uri, new String[]{OpenableColumns.SIZE}, null, null, null)) {
            if (cursor != null && cursor.moveToFirst()) {
                int idx = cursor.getColumnIndex(OpenableColumns.SIZE);
                if (idx >= 0 && !cursor.isNull(idx)) {
                    return cursor.getLong(idx);
                }
            }
        } catch (Throwable ignored) {
        }
        return -1L;
    }

    private String readAssetText(String assetName) throws IOException {
        try (InputStream is = getAssets().open(assetName);
             BufferedReader br = new BufferedReader(new InputStreamReader(is, StandardCharsets.UTF_8))) {
            StringBuilder sb = new StringBuilder();
            String line;
            while ((line = br.readLine()) != null) {
                sb.append(line).append('\n');
            }
            return sb.toString();
        }
    }

    private String readFileText(File file) throws IOException {
        try (FileInputStream fis = new FileInputStream(file);
             BufferedReader br = new BufferedReader(new InputStreamReader(fis, StandardCharsets.UTF_8))) {
            StringBuilder sb = new StringBuilder();
            String line;
            while ((line = br.readLine()) != null) {
                sb.append(line).append('\n');
            }
            return sb.toString();
        }
    }

    private void copyAssetToFile(String assetName, File dest) throws IOException {
        File parent = dest.getParentFile();
        if (parent != null && !parent.exists()) {
            parent.mkdirs();
        }
        try (InputStream in = getAssets().open(assetName);
             FileOutputStream out = new FileOutputStream(dest)) {
            byte[] buf = new byte[32768];
            int n;
            while ((n = in.read(buf)) > 0) {
                out.write(buf, 0, n);
            }
        }
    }

    private void unzipAsset(String assetName, File destDir) throws IOException {
        if (!destDir.exists()) {
            destDir.mkdirs();
        }
        String canonicalDest = destDir.getCanonicalPath() + File.separator;
        try (ZipInputStream zis = new ZipInputStream(new BufferedInputStream(getAssets().open(assetName)))) {
            ZipEntry entry;
            byte[] buf = new byte[32768];
            while ((entry = zis.getNextEntry()) != null) {
                File outFile = new File(destDir, entry.getName());
                String canonicalOut = outFile.getCanonicalPath();
                if (!canonicalOut.startsWith(canonicalDest)) {
                    throw new IOException("Zip traversal blocked: " + entry.getName());
                }
                if (entry.isDirectory()) {
                    outFile.mkdirs();
                } else {
                    File parent = outFile.getParentFile();
                    if (parent != null && !parent.exists()) {
                        parent.mkdirs();
                    }
                    try (FileOutputStream fos = new FileOutputStream(outFile)) {
                        int n;
                        while ((n = zis.read(buf)) > 0) {
                            fos.write(buf, 0, n);
                        }
                    }
                }
                zis.closeEntry();
            }
        }
    }

    private void deleteRecursive(File target) {
        if (!target.exists()) {
            return;
        }
        if (target.isDirectory()) {
            File[] children = target.listFiles();
            if (children != null) {
                for (File child : children) {
                    deleteRecursive(child);
                }
            }
        }
        target.delete();
    }
}
