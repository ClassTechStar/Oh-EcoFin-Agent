package club.oh.ecofin.agent;

import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.pm.PackageInfo;
import android.net.Uri;
import android.provider.Settings;

import androidx.core.content.FileProvider;

import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Set;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * 应用内自更新（v1.1.4）：检查 GitHub Release → 下载 APK（SHA-256 校验）→ 拉起系统安装器。
 *
 * 规则（版本比较 / 主机白名单 / 安装包命名 / 错误措辞）在 {@link AppUpdateRules}，与桌面端
 * backend/ops/updater.py 同口径；本类只负责 Android 侧的网络、文件与系统交互。
 *
 * 「安装未知应用」授权（Android 8+）与系统安装器的确认是系统硬性要求，无法绕过：
 * 首次更新会先跳转系统设置，返回后由 handleOnResume 续装。
 */
@CapacitorPlugin(name = "AppUpdate")
public class AppUpdatePlugin extends Plugin {
    private static final String APK_MIME = "application/vnd.android.package-archive";
    private static final String USER_AGENT = "oh-ecofin-agent-android";
    private static final int CONNECT_TIMEOUT_MS = 15_000;
    private static final int READ_TIMEOUT_MS = 30_000;
    private static final int MAX_REDIRECTS = 8;
    private static final int MAX_MANIFEST_BYTES = 2 * 1024 * 1024;
    private static final long MAX_APK_BYTES = 1024L * 1024 * 1024;
    private static final int MAX_NOTES_CHARS = 8000;

    private final ExecutorService io = Executors.newSingleThreadExecutor(runnable -> {
        Thread thread = new Thread(runnable, "finagent-app-update");
        thread.setDaemon(true);
        return thread;
    });

    /** 一次只允许一个下载安装任务（check 不占位）。 */
    private volatile boolean busy = false;
    /** 最近一次 check 使用的 apiBase：下载阶段据此确定主机白名单。 */
    private volatile String apiBase = AppUpdateRules.DEFAULT_API_BASE;
    // 等待「安装未知应用」授权期间挂起的调用：io 线程与主线程（handleOnResume）都会访问，需同步
    private PluginCall pendingInstallCall;
    private File pendingApk;

    /** 检查更新：读取 <apiBase>/repos/<owner/repo>/releases/latest，与当前 versionName 比较。 */
    @PluginMethod
    public void check(final PluginCall call) {
        final String base;
        try {
            base = AppUpdateRules.normalizeBase(call.getString("apiBase"));
        } catch (AppUpdateRules.UpdateError e) {
            call.reject(e.getMessage(), e.code);
            return;
        }
        apiBase = base;
        final Set<String> allowed = AppUpdateRules.allowedHosts(base);
        io.execute(() -> {
            try {
                String current = appVersionName();
                String url = base + "/repos/" + AppUpdateRules.DEFAULT_REPO + "/releases/latest";
                String body = readUtf8(open(url, "application/vnd.github+json, application/json", false, allowed));
                if (!body.trim().startsWith("{")) {
                    throw new AppUpdateRules.UpdateError("更新源返回格式异常", "bad_manifest");
                }
                JSObject latest = latestInfo(new JSONObject(body));
                boolean newer = AppUpdateRules.isNewer(latest.optString("version"), current);
                JSObject ret = new JSObject();
                ret.put("ok", true);
                ret.put("current_version", current);
                ret.put("latest", latest);
                ret.put("has_update", newer);
                ret.put("source", "github:" + AppUpdateRules.DEFAULT_REPO);
                call.resolve(ret);
            } catch (Exception e) {
                call.reject(messageOf(e), codeOf(e), e);
            }
        });
    }

    /** 下载安装包 → SHA-256 / 包名校验 → 拉起系统安装器（首次需「安装未知应用」授权）。 */
    @PluginMethod
    public void downloadAndInstall(final PluginCall call) {
        final String url = call.getString("url");
        final String name = AppUpdateRules.apkFileName(call.getString("name"), url);
        if (url == null || url.isEmpty()) {
            call.reject("缺少安装包下载地址", "bad_request");
            return;
        }
        if (name == null) {
            call.reject("安装包文件名不符合约定（应为 OhEcoFin-Agent-<版本>.apk）", "bad_asset");
            return;
        }
        final long expectedSize = call.getData().optLong("size", 0L);
        final String expectedSha = AppUpdateRules.digest(call.getString("sha256"));
        final Set<String> allowedHosts = AppUpdateRules.allowedHosts(apiBase);
        synchronized (this) {
            if (busy && pendingInstallCall == null) {
                call.reject("已有更新任务正在进行", "busy");
                return;
            }
            // 页面刷新会丢失旧调用的回调：等待授权中的旧请求让位给新请求
            if (pendingInstallCall != null) {
                pendingInstallCall.reject("已被新的更新请求取代", "superseded");
                pendingInstallCall = null;
                pendingApk = null;
            }
            busy = true;
        }
        io.execute(() -> {
            try {
                File apk = download(call, url, name, expectedSize, expectedSha, allowedHosts);
                verifyApk(apk);
                install(call, apk);
            } catch (Exception e) {
                busy = false;
                call.reject(messageOf(e), codeOf(e), e);
            }
        });
    }

    /** 用系统浏览器打开发布页（WebView 内的 window.open 行为不可控）。 */
    @PluginMethod
    public void openUrl(final PluginCall call) {
        String url = call.getString("url");
        if (url == null || !(url.startsWith("https://") || url.startsWith("http://"))) {
            call.reject("无效的链接", "bad_url");
            return;
        }
        final Intent intent = new Intent(Intent.ACTION_VIEW, Uri.parse(url));
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        getActivity().runOnUiThread(() -> {
            try {
                getActivity().startActivity(intent);
                call.resolve();
            } catch (ActivityNotFoundException e) {
                call.reject("没有可打开链接的应用", "unsupported");
            }
        });
    }

    /** 用户从「安装未知应用」设置页返回：已授权则继续安装，否则明确告知未安装。 */
    @Override
    protected void handleOnResume() {
        final PluginCall call;
        final File apk;
        synchronized (this) {
            call = pendingInstallCall;
            apk = pendingApk;
            pendingInstallCall = null;
            pendingApk = null;
        }
        if (call == null || apk == null) {
            return;
        }
        try {
            if (!apk.isFile()) {
                throw new AppUpdateRules.UpdateError("安装包已失效，请重新检查更新", "io");
            }
            if (!getContext().getPackageManager().canRequestPackageInstalls()) {
                throw new AppUpdateRules.UpdateError(
                        "未授予「安装未知应用」权限，更新未安装；重试并在系统设置中允许即可", "permission");
            }
            launchInstaller(call, apk);
        } catch (Exception e) {
            busy = false;
            call.reject(messageOf(e), codeOf(e), e);
        }
    }

    @Override
    protected void handleOnDestroy() {
        io.shutdownNow();
        super.handleOnDestroy();
    }

    // ---------- 安装 ----------

    private void install(final PluginCall call, final File apk) throws Exception {
        if (getContext().getPackageManager().canRequestPackageInstalls()) {
            launchInstaller(call, apk);
            return;
        }
        // 首次：引导到系统设置授予「安装未知应用」，返回后由 handleOnResume 继续
        synchronized (this) {
            pendingInstallCall = call;
            pendingApk = apk;
        }
        final Intent settings = new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                Uri.parse("package:" + getContext().getPackageName()));
        getActivity().runOnUiThread(() -> {
            try {
                getActivity().startActivity(settings);
            } catch (ActivityNotFoundException e) {
                PluginCall pending;
                synchronized (AppUpdatePlugin.this) {
                    pending = pendingInstallCall;
                    pendingInstallCall = null;
                    pendingApk = null;
                }
                if (pending != null) {
                    busy = false;
                    pending.reject("当前系统不支持自动安装，请手动下载 APK 安装", "unsupported");
                }
            }
        });
    }

    private void launchInstaller(final PluginCall call, final File apk) throws Exception {
        final Uri uri = FileProvider.getUriForFile(getContext(),
                getContext().getPackageName() + ".fileprovider", apk);
        final Intent intent = new Intent(Intent.ACTION_VIEW);
        intent.setDataAndType(uri, APK_MIME);
        intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
        getActivity().runOnUiThread(() -> {
            try {
                getActivity().startActivity(intent);
                JSObject ret = new JSObject();
                ret.put("ok", true);
                ret.put("installer", true);
                call.resolve(ret);
            } catch (ActivityNotFoundException e) {
                call.reject("无法打开系统安装器，请手动下载 APK 安装", "unsupported");
            } finally {
                busy = false;
            }
        });
    }

    private void verifyApk(File apk) throws AppUpdateRules.UpdateError {
        PackageInfo info = getContext().getPackageManager().getPackageArchiveInfo(apk.getAbsolutePath(), 0);
        // 包名必须一致；签名一致性由系统在覆盖安装时强制校验
        if (info == null || !getContext().getPackageName().equals(info.packageName)) {
            apk.delete();
            throw new AppUpdateRules.UpdateError("安装包包名与本应用不一致，已放弃安装", "wrong_package");
        }
    }

    // ---------- 下载 ----------

    private File download(PluginCall call, String url, String name, long expectedSize, String expectedSha,
                          Set<String> allowedHosts) throws Exception {
        File dir = new File(getContext().getCacheDir(), "updates");
        if (!dir.isDirectory() && !dir.mkdirs()) {
            throw new AppUpdateRules.UpdateError("无法创建更新缓存目录", "io");
        }
        cleanStale(dir);
        File part = new File(dir, name + ".part");
        File target = new File(dir, name);
        part.delete();
        target.delete();

        long received = 0;
        long total;
        String actualSha;
        HttpURLConnection conn = open(url, "application/octet-stream", true, allowedHosts);
        try {
            total = conn.getContentLengthLong();
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            try (InputStream in = conn.getInputStream(); OutputStream out = new FileOutputStream(part)) {
                byte[] buffer = new byte[64 * 1024];
                long lastEmit = 0;
                int n;
                while ((n = in.read(buffer)) > 0) {
                    out.write(buffer, 0, n);
                    digest.update(buffer, 0, n);
                    received += n;
                    if (received > MAX_APK_BYTES) {
                        throw new AppUpdateRules.UpdateError("安装包超过大小上限，已中止下载", "too_large");
                    }
                    long now = System.currentTimeMillis();
                    if (now - lastEmit >= 350) {
                        emitProgress(received, total);
                        lastEmit = now;
                    }
                }
                actualSha = hex(digest.digest());
            }
        } catch (IOException e) {
            part.delete();
            throw new AppUpdateRules.UpdateError("安装包下载中断，请检查网络后重试", "network");
        } finally {
            conn.disconnect();
        }
        emitProgress(received, total > 0 ? total : received);

        AppUpdateRules.UpdateError failure = null;
        try {
            try (FileInputStream in = new FileInputStream(part)) {
                if (in.read() != 'P' || in.read() != 'K') {
                    // APK 即 zip：非 PK 头说明拿到的不是安装包（例如下载地址返回了网页/JSON）
                    failure = new AppUpdateRules.UpdateError("下载的文件不是有效的安装包，已放弃安装", "bad_file");
                }
            }
            if (failure == null && expectedSize > 0 && received != expectedSize) {
                failure = new AppUpdateRules.UpdateError("安装包不完整（大小与更新源记录不一致），已放弃安装", "size_mismatch");
            }
            if (failure == null && expectedSha != null && !expectedSha.equals(actualSha)) {
                failure = new AppUpdateRules.UpdateError("安装包校验失败（SHA-256 不匹配），已放弃安装", "checksum");
            }
            if (failure == null && !part.renameTo(target)) {
                failure = new AppUpdateRules.UpdateError("无法保存安装包，请检查存储空间", "io");
            }
        } finally {
            if (failure != null) {
                part.delete();
            }
        }
        if (failure != null) {
            throw failure;
        }
        return target;
    }

    /** 建立 HTTP 连接；重定向逐跳校验（GitHub 资产下载会 302 到对象存储签名地址）。 */
    private HttpURLConnection open(String url, String accept, boolean downloading, Set<String> allowedHosts)
            throws Exception {
        String current = url;
        for (int hop = 0; ; hop++) {
            if (!AppUpdateRules.isUrlAllowed(current, allowedHosts)) {
                throw new AppUpdateRules.UpdateError(
                        "地址不在允许的主机白名单内：" + AppUpdateRules.hostOf(current), "blocked_host");
            }
            HttpURLConnection conn = (HttpURLConnection) new URL(current).openConnection();
            conn.setInstanceFollowRedirects(false);
            conn.setConnectTimeout(CONNECT_TIMEOUT_MS);
            conn.setReadTimeout(READ_TIMEOUT_MS);
            conn.setRequestProperty("User-Agent", USER_AGENT);
            conn.setRequestProperty("Accept", accept);
            int code;
            try {
                code = conn.getResponseCode();
            } catch (IOException e) {
                conn.disconnect();
                String host = AppUpdateRules.hostOf(current);
                throw new AppUpdateRules.UpdateError(downloading
                        ? "安装包下载中断（" + host + "），请检查网络后重试"
                        : "无法连接更新源（" + host + "）", "network");
            }
            if (code >= 300 && code < 400) {
                String location = conn.getHeaderField("Location");
                conn.disconnect();
                if (location == null || hop >= MAX_REDIRECTS) {
                    throw new AppUpdateRules.UpdateError("更新源重定向异常", "redirect");
                }
                current = new URL(new URL(current), location).toString();
                continue;
            }
            if (code >= 400) {
                conn.disconnect();
                throw new AppUpdateRules.UpdateError(
                        AppUpdateRules.httpMessage(code, downloading, AppUpdateRules.hostOf(current)), "http");
            }
            return conn;
        }
    }

    private static String readUtf8(HttpURLConnection conn) throws Exception {
        try {
            long declared = conn.getContentLengthLong();
            if (declared > MAX_MANIFEST_BYTES) {
                throw new AppUpdateRules.UpdateError("更新源返回内容过大", "bad_manifest");
            }
            try (InputStream in = conn.getInputStream();
                 ByteArrayOutputStream out = new ByteArrayOutputStream()) {
                byte[] buffer = new byte[16 * 1024];
                int n;
                while ((n = in.read(buffer)) > 0) {
                    if (out.size() + n > MAX_MANIFEST_BYTES) {
                        throw new AppUpdateRules.UpdateError("更新源返回内容过大", "bad_manifest");
                    }
                    out.write(buffer, 0, n);
                }
                return new String(out.toByteArray(), StandardCharsets.UTF_8);
            }
        } catch (IOException e) {
            throw new AppUpdateRules.UpdateError(
                    "无法读取更新源响应（" + AppUpdateRules.hostOf(conn.getURL().toString()) + "）", "network");
        } finally {
            conn.disconnect();
        }
    }

    // ---------- 发布信息 ----------

    private static JSObject latestInfo(JSONObject release)
            throws JSONException, AppUpdateRules.UpdateError {
        String tag = firstNonEmpty(release.optString("tag_name"), release.optString("tag"));
        String version = AppUpdateRules.extractVersion(tag, release.optString("version"), release.optString("name"));
        if (version.isEmpty()) {
            throw new AppUpdateRules.UpdateError("更新源未提供可识别的版本号", "bad_manifest");
        }
        String notes = firstNonEmpty(release.optString("body"), release.optString("notes"));
        JSObject latest = new JSObject();
        latest.put("version", version);
        latest.put("title", firstNonEmpty(release.optString("name"), tag, version));
        latest.put("notes", notes.length() > MAX_NOTES_CHARS ? notes.substring(0, MAX_NOTES_CHARS) : notes);
        latest.put("html_url", release.optString("html_url"));
        latest.put("published_at", release.optString("published_at"));
        latest.put("tag", tag);
        latest.put("android", androidAsset(release, version));
        return latest;
    }

    /** 按命名约定挑 APK；同名多份时优先文件名内含本次版本号的那份（与桌面端 pick_asset 一致）。 */
    private static JSObject androidAsset(JSONObject release, String version) {
        JSONArray assets = release.optJSONArray("assets");
        JSObject found = null;
        JSObject preferred = null;
        for (int i = 0; assets != null && i < assets.length(); i++) {
            JSONObject asset = assets.optJSONObject(i);
            if (asset == null) {
                continue;
            }
            String url = firstNonEmpty(asset.optString("browser_download_url"), asset.optString("url"));
            String name = AppUpdateRules.apkFileName(asset.optString("name"), url);
            if (name == null || url.isEmpty()) {
                continue;
            }
            JSObject item = new JSObject();
            item.put("name", name);
            item.put("url", url);
            item.put("size", asset.optLong("size", 0L));
            item.put("sha256", AppUpdateRules.digest(asset.optString("digest", asset.optString("sha256"))));
            if (found == null) {
                found = item;
            }
            if (preferred == null && name.contains(version)) {
                preferred = item;
            }
        }
        return preferred != null ? preferred : found;
    }

    private String appVersionName() {
        try {
            return getContext().getPackageManager()
                    .getPackageInfo(getContext().getPackageName(), 0).versionName;
        } catch (Exception e) {
            return "";
        }
    }

    // ---------- 小工具 ----------

    private void emitProgress(long received, long total) {
        JSObject data = new JSObject();
        data.put("received", received);
        data.put("total", total);
        notifyListeners("downloadProgress", data);
    }

    /** 清理上次残留的安装包（已装完或失败遗留），避免缓存无限增长。 */
    private static void cleanStale(File dir) {
        File[] files = dir.listFiles();
        if (files == null) {
            return;
        }
        for (File file : files) {
            file.delete();
        }
    }

    private static String hex(byte[] bytes) {
        StringBuilder sb = new StringBuilder(bytes.length * 2);
        for (byte b : bytes) {
            sb.append(Character.forDigit((b >> 4) & 0xF, 16)).append(Character.forDigit(b & 0xF, 16));
        }
        return sb.toString();
    }

    private static String firstNonEmpty(String... values) {
        for (String value : values) {
            if (value != null && !value.isEmpty()) {
                return value;
            }
        }
        return "";
    }

    private static String messageOf(Exception e) {
        if (e instanceof AppUpdateRules.UpdateError) {
            return e.getMessage();
        }
        if (e instanceof JSONException) {
            return "更新源返回格式异常";
        }
        if (e instanceof IOException) {
            return "更新失败：网络或存储异常，请稍后重试";
        }
        return e.getMessage() != null ? e.getMessage() : "更新失败";
    }

    private static String codeOf(Exception e) {
        if (e instanceof AppUpdateRules.UpdateError) {
            return ((AppUpdateRules.UpdateError) e).code;
        }
        if (e instanceof JSONException) {
            return "bad_manifest";
        }
        return "error";
    }
}
