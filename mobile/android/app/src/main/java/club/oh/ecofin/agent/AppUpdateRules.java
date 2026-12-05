package club.oh.ecofin.agent;

import java.net.URI;
import java.net.URISyntaxException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * 应用内更新的纯规则层：版本比较、更新源地址白名单、安装包命名约定、错误措辞。
 *
 * 与桌面端 backend/ops/updater.py 同口径（两端各有一套单元测试守护同一批用例）：
 * 不依赖 Android，便于 JVM 单元测试（app/src/test）。
 */
public final class AppUpdateRules {
    public static final String DEFAULT_API_BASE = "https://api.github.com";
    public static final String DEFAULT_REPO = "ClassTechStar/Oh-EcoFin-Agent";

    /** GitHub Release 查询与下载涉及的主机；自定义镜像仅追加其自身主机。 */
    private static final List<String> GITHUB_HOSTS = Arrays.asList(
            "api.github.com", "github.com", "objects.githubusercontent.com",
            "release-assets.githubusercontent.com");
    /** 明文 http 仅放行回环：本机调试与模拟器宿主（10.0.2.2 = 模拟器内的宿主机回环）。 */
    private static final List<String> LOOPBACK_HOSTS = Arrays.asList(
            "127.0.0.1", "localhost", "::1", "[::1]", "10.0.2.2");
    private static final Pattern APK_NAME =
            Pattern.compile("^OhEcoFin-Agent-[0-9A-Za-z.\\-()+]+\\.apk$", Pattern.CASE_INSENSITIVE);
    private static final Pattern SHA256 = Pattern.compile("^[0-9a-f]{64}$");
    private static final Pattern VERSION =
            Pattern.compile("(\\d+)\\.(\\d+)(?:\\.(\\d+))?(?:\\.(\\d+))?");
    private static final Pattern PRERELEASE = Pattern.compile(
            "\\s*[-_. ]?(alpha|beta|rc|pre|preview|dev|a|b)(?![a-z])", Pattern.CASE_INSENSITIVE);

    private AppUpdateRules() {
    }

    /** 可直接展示给用户的一句错误；code 供前端区分（busy / checksum / permission …）。 */
    public static final class UpdateError extends Exception {
        public final String code;

        public UpdateError(String message, String code) {
            super(message);
            this.code = code;
        }
    }

    // ---------- 版本 ----------

    /** 归一为 5 元组 (major, minor, patch, build, isRelease)；无法识别返回 null。预发布低于同号正式版。 */
    public static long[] parseVersion(String text) {
        if (text == null) {
            return null;
        }
        Matcher m = VERSION.matcher(text);
        if (!m.find()) {
            return null;
        }
        long[] v = new long[5];
        try {
            for (int i = 0; i < 4; i++) {
                String group = m.group(i + 1);
                v[i] = group == null ? 0 : Long.parseLong(group);
            }
        } catch (NumberFormatException e) {
            return null;
        }
        // 预发布标记只认紧随版本号之后的部分（与 Python 的 re.match 一致）
        Matcher pre = PRERELEASE.matcher(text).region(m.end(), text.length());
        v[4] = pre.lookingAt() ? 0 : 1;
        return v;
    }

    public static String formatVersion(long[] v) {
        List<String> nums = new ArrayList<>();
        for (int i = 0; i < 4; i++) {
            nums.add(String.valueOf(v[i]));
        }
        while (nums.size() > 1 && "0".equals(nums.get(nums.size() - 1))) {
            nums.remove(nums.size() - 1);
        }
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < nums.size(); i++) {
            if (i > 0) {
                sb.append('.');
            }
            sb.append(nums.get(i));
        }
        if (v[4] == 0) {
            sb.append("-pre");
        }
        return sb.toString();
    }

    /** candidate 是否严格新于 current；任一方无法识别即视为「不更新」（宁可不动也不误升）。 */
    public static boolean isNewer(String candidate, String current) {
        long[] c = parseVersion(candidate);
        long[] cur = parseVersion(current);
        if (c == null || cur == null) {
            return false;
        }
        for (int i = 0; i < 5; i++) {
            if (c[i] != cur[i]) {
                return c[i] > cur[i];
            }
        }
        return false;
    }

    /** 依次从若干候选串提取版本号数字串（如 'v1.1.4' → '1.1.4'）。 */
    public static String extractVersion(String... texts) {
        if (texts == null) {
            return "";
        }
        for (String text : texts) {
            long[] v = parseVersion(text);
            if (v != null) {
                return formatVersion(v);
            }
        }
        return "";
    }

    // ---------- 更新源地址 ----------

    public static boolean hostAllowed(String host, Set<String> allowedHosts) {
        String h = host == null ? "" : host.toLowerCase(Locale.ROOT);
        for (String allowed : allowedHosts) {
            if (h.equals(allowed) || h.endsWith("." + allowed)) {
                return true;
            }
        }
        return false;
    }

    /** https + 主机白名单；明文 http 仅回环（本地联调 / 自动化测试），外网一律 TLS。 */
    public static boolean isUrlAllowed(String url, Set<String> allowedHosts) {
        if (url == null) {
            return false;
        }
        try {
            URI u = new URI(url);
            String scheme = u.getScheme() == null ? "" : u.getScheme().toLowerCase(Locale.ROOT);
            String host = u.getHost() == null ? "" : u.getHost().toLowerCase(Locale.ROOT);
            if (scheme.equals("https")) {
                return hostAllowed(host, allowedHosts);
            }
            return scheme.equals("http") && LOOPBACK_HOSTS.contains(host);
        } catch (URISyntaxException e) {
            return false;
        }
    }

    /** GitHub 主机 + 自定义 apiBase 的主机（apiBase 为空即默认官方源）。 */
    public static Set<String> allowedHosts(String apiBase) {
        Set<String> hosts = new HashSet<>(GITHUB_HOSTS);
        String host = hostOf(apiBase);
        if (!host.isEmpty()) {
            hosts.add(host);
        }
        return Collections.unmodifiableSet(hosts);
    }

    /** 规整自定义 apiBase：去尾斜杠；空 = 官方源；非空必须是允许的地址。 */
    public static String normalizeBase(String raw) throws UpdateError {
        String base = raw == null ? "" : raw.trim().replaceAll("/+$", "");
        if (base.isEmpty()) {
            return DEFAULT_API_BASE;
        }
        if (!isUrlAllowed(base + "/", allowedHosts(base))) {
            throw new UpdateError("更新源地址无效（外网须为 https，仅本机地址允许 http）", "invalid_source");
        }
        return base;
    }

    static String hostOf(String url) {
        if (url == null) {
            return "";
        }
        try {
            String host = URI.create(url).getHost();
            return host == null ? "" : host.toLowerCase(Locale.ROOT);
        } catch (IllegalArgumentException e) {
            return "";
        }
    }

    /** 查询 / 下载两个阶段的 HTTP 错误措辞（与桌面端一致）。 */
    public static String httpMessage(int code, boolean downloading, String host) {
        if (downloading) {
            return "安装包下载失败（HTTP " + code + "）";
        }
        if (code == 404) {
            return "更新源上还没有可用的正式版本（404）";
        }
        if (code == 403) {
            return "更新源限流（403），请稍后再试";
        }
        return "更新源返回 HTTP " + code;
    }

    // ---------- 安装包 ----------

    /** 文件名须符合 OhEcoFin-Agent-<版本>.apk；优先用更新源给出的 name，否则取 URL 末段。 */
    public static String apkFileName(String name, String url) {
        String candidate = name == null || name.trim().isEmpty() ? lastSegment(url) : name.trim();
        return APK_NAME.matcher(candidate).matches() ? candidate : null;
    }

    private static String lastSegment(String url) {
        if (url == null) {
            return "";
        }
        String path;
        try {
            String p = URI.create(url).getPath();
            path = p == null ? "" : p;
        } catch (IllegalArgumentException e) {
            return "";
        }
        int slash = path.lastIndexOf('/');
        return slash >= 0 ? path.substring(slash + 1) : path;
    }

    /** GitHub 资产 digest 形如 'sha256:<hex>'；兼容裸 hex。非 sha256 算法视为未知（null）。 */
    public static String digest(String value) {
        if (value == null) {
            return null;
        }
        String text = value.trim().toLowerCase(Locale.ROOT);
        if (text.startsWith("sha256:")) {
            text = text.substring(7);
        }
        return SHA256.matcher(text).matches() ? text : null;
    }
}
