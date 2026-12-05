package club.oh.ecofin.agent;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import org.junit.Test;

import java.util.Collections;
import java.util.HashSet;
import java.util.Set;

/** 应用内更新规则层单测：用例与 backend 的 tests/test_updater.py 一一对应（两端同口径）。 */
public class AppUpdateRulesTest {

    // ---------- 版本解析 ----------

    @Test
    public void parsesAndFormatsVersions() {
        assertEquals("1.1.4", formatted("1.1.4"));
        assertEquals("1.1.4", formatted("v1.1.4"));
        assertEquals("1.1.4", formatted("1.1.4-node"));
        assertEquals("1.2", formatted(" 1.2.0 "));
        assertEquals("1.1.4-pre", formatted("1.1.4-rc1"));
        assertEquals("1.1.4-pre", formatted(" 1.1.4-beta "));
        assertEquals("1.1.4-pre", formatted("1.1.4.dev3"));
        assertEquals("1.1.4-pre", formatted("1.1.4_preview"));
        assertEquals("1.1.4-pre", formatted("1.1.4-Alpha.1"));
        assertNull(AppUpdateRules.parseVersion("banana"));
        assertNull(AppUpdateRules.parseVersion(""));
        assertNull(AppUpdateRules.parseVersion(null));
        assertEquals("1.1.4", AppUpdateRules.extractVersion("v1.1.4", "ignored"));
        assertEquals("1.2", AppUpdateRules.extractVersion(null, "no-version", "release 1.2.0"));
        assertEquals("", AppUpdateRules.extractVersion("banana", null));
    }

    private static String formatted(String text) {
        long[] v = AppUpdateRules.parseVersion(text);
        assertNotNull(text, v);
        return AppUpdateRules.formatVersion(v);
    }

    @Test
    public void comparesVersionsNumerically() {
        assertTrue(AppUpdateRules.isNewer("1.1.5", "1.1.4"));
        assertTrue(AppUpdateRules.isNewer("v1.1.5", "1.1.4"));
        assertTrue(AppUpdateRules.isNewer("2.0", "1.9.9"));
        assertTrue(AppUpdateRules.isNewer("1.1.10", "1.1.9"));
        assertTrue(AppUpdateRules.isNewer("10.0", "9.99"));
        assertTrue(AppUpdateRules.isNewer("1.1.4", "1.1.4-rc1"));
        // 预发布只低于「同号」正式版：1.1.4-rc1 仍高于 1.1（与 Python is_newer 一致）
        assertTrue(AppUpdateRules.isNewer("1.1.4-rc1", "1.1"));
        assertFalse(AppUpdateRules.isNewer("1.1", "1.1.4-rc1"));
        assertTrue(AppUpdateRules.isNewer("1.1.4-node", "1.1.3"));
        assertTrue(AppUpdateRules.isNewer("1.1.5", "1.1.4-node"));
        assertFalse(AppUpdateRules.isNewer("1.1.4", "1.1.4"));
        assertFalse(AppUpdateRules.isNewer("1.1.4", "v1.1.4"));
        assertFalse(AppUpdateRules.isNewer("1.1.4", "1.1.4.0"));
        assertFalse(AppUpdateRules.isNewer("1.1.4-rc1", "1.1.4"));
        assertFalse(AppUpdateRules.isNewer("1.1.3", "1.1.4"));
        // 任一方无法识别即不更新（宁可不动也不误升）
        assertFalse(AppUpdateRules.isNewer("banana", "1.1.4"));
        assertFalse(AppUpdateRules.isNewer("1.1.5", "banana"));
        assertFalse(AppUpdateRules.isNewer("1.1.5", null));
    }

    // ---------- 更新源地址白名单 ----------

    @Test
    public void allowsGitHubHostsOverTls() {
        assertTrue(allowed("https://api.github.com/repos/o/r/releases/latest"));
        assertTrue(allowed("https://github.com/o/r/releases/download/1.1.4/OhEcoFin-Agent-1.1.4.apk"));
        assertTrue(allowed("https://release-assets.githubusercontent.com/github-release-assets/1?sig=abc"));
        assertTrue(allowed("https://objects.githubusercontent.com/1"));
    }

    @Test
    public void blocksEverythingElse() {
        assertFalse(allowed("https://evil.example/OhEcoFin-Agent-9.9.9.apk"));
        // 后缀伪装不算子域
        assertFalse(allowed("https://api.github.com.evil.example/x.apk"));
        assertFalse(allowed("https://notapi.github.com.evil.example/x.apk"));
        // 白名单主机也不许明文
        assertFalse(allowed("http://github.com/o/r/releases/download/x.apk"));
        assertFalse(allowed("http://api.github.com/repos/o/r/releases/latest"));
        assertFalse(allowed("file:///sdcard/OhEcoFin-Agent-9.9.9.apk"));
        assertFalse(allowed("javascript:alert(1)"));
        assertFalse(allowed("https:///no-host"));
        assertFalse(allowed(null));
        assertFalse(allowed(""));
    }

    @Test
    public void allowsLoopbackCleartextOnly() {
        assertTrue(allowed("http://127.0.0.1:8000/repos/o/r/releases/latest"));
        assertTrue(allowed("http://localhost:8000/asset/x.apk"));
        assertTrue(allowed("http://[::1]:8000/x.apk"));
        // 模拟器宿主回环（10.0.2.2）仅用于本地联调
        assertTrue(allowed("http://10.0.2.2:8000/x.apk"));
        assertFalse(allowed("http://192.168.1.5:8000/x.apk"));
        assertFalse(allowed("http://10.0.2.3:8000/x.apk"));
    }

    @Test
    public void customMirrorOnlyAddsItsOwnHost() {
        Set<String> mirror = AppUpdateRules.allowedHosts("https://mirror.example.com/api");
        assertTrue(allowed("https://mirror.example.com/api/repos/o/r/releases/latest", mirror));
        assertTrue(allowed("https://sub.mirror.example.com/x.apk", mirror));
        assertFalse(allowed("https://other.example.com/x.apk", mirror));
        assertFalse(allowed("http://mirror.example.com/x.apk", mirror));
        // GitHub 主机始终可用（镜像返回官方 browser_download_url 时仍可下载）
        assertTrue(allowed("https://github.com/o/r/releases/download/x.apk", mirror));
        assertTrue(allowed("http://10.0.2.2:8000/x.apk", mirror));
    }

    private static boolean allowed(String url) {
        return allowed(url, AppUpdateRules.allowedHosts(null));
    }

    private static boolean allowed(String url, Set<String> hosts) {
        return AppUpdateRules.isUrlAllowed(url, hosts);
    }

    @Test
    public void subdomainSuffixMatching() {
        Set<String> example = new HashSet<>(Collections.singletonList("example.com"));
        assertTrue(AppUpdateRules.hostAllowed("example.com", example));
        assertTrue(AppUpdateRules.hostAllowed("a.example.com", example));
        assertTrue(AppUpdateRules.hostAllowed("A.Example.COM", example));
        assertFalse(AppUpdateRules.hostAllowed("notexample.com", example));
        assertFalse(AppUpdateRules.hostAllowed("example.com.evil.net", example));
        assertFalse(AppUpdateRules.hostAllowed("", example));
        assertFalse(AppUpdateRules.hostAllowed(null, example));
    }

    @Test
    public void normalizesApiBase() throws Exception {
        assertEquals(AppUpdateRules.DEFAULT_API_BASE, AppUpdateRules.normalizeBase(null));
        assertEquals(AppUpdateRules.DEFAULT_API_BASE, AppUpdateRules.normalizeBase(""));
        assertEquals(AppUpdateRules.DEFAULT_API_BASE, AppUpdateRules.normalizeBase("   "));
        assertEquals("https://mirror.example.com/api", AppUpdateRules.normalizeBase(" https://mirror.example.com/api/ "));
        assertEquals("http://10.0.2.2:8000", AppUpdateRules.normalizeBase("http://10.0.2.2:8000//"));
        String[] rejected = {"http://mirror.example.com", "ftp://api.github.com", "https://", "mirror.example.com"};
        for (String bad : rejected) {
            try {
                AppUpdateRules.normalizeBase(bad);
                fail("should reject: " + bad);
            } catch (AppUpdateRules.UpdateError expected) {
                assertEquals("invalid_source", expected.code);
            }
        }
    }

    // ---------- 安装包命名与摘要 ----------

    @Test
    public void apkFileNamesFollowConvention() {
        String good = "OhEcoFin-Agent-1.1.4.apk";
        assertEquals(good, AppUpdateRules.apkFileName(good, "https://x/y.apk"));
        assertEquals(good, AppUpdateRules.apkFileName(null,
                "https://github.com/o/r/releases/download/1.1.4/OhEcoFin-Agent-1.1.4.apk"));
        assertEquals(good, AppUpdateRules.apkFileName("", "https://x/asset/OhEcoFin-Agent-1.1.4.apk?x=1"));
        assertEquals("OhEcoFin-Agent-1.1.4-rc1.apk",
                AppUpdateRules.apkFileName("OhEcoFin-Agent-1.1.4-rc1.apk", null));
        assertNull(AppUpdateRules.apkFileName("evil.apk", null));
        assertNull(AppUpdateRules.apkFileName("../OhEcoFin-Agent-9.9.9.apk", null));
        assertNull(AppUpdateRules.apkFileName("OhEcoFinAgent-Setup-1.1.4.exe", null));
        assertNull(AppUpdateRules.apkFileName("OhEcoFin-Agent-1.1.4.apk.exe", null));
        assertNull(AppUpdateRules.apkFileName(null, null));
        assertNull(AppUpdateRules.apkFileName(null, "https://x/%2e%2e/evil.apk"));
    }

    @Test
    public void digestsAcceptSha256Only() {
        String hex = "e7c891fdd3f7f4dd8bf8737bf9d9e1876ce0596684f65d161459dc8910fd6b12";
        assertEquals(hex, AppUpdateRules.digest("sha256:" + hex));
        assertEquals(hex, AppUpdateRules.digest(hex.toUpperCase()));
        assertNull(AppUpdateRules.digest("sha384:" + hex + "00"));
        assertNull(AppUpdateRules.digest("zz"));
        assertNull(AppUpdateRules.digest(null));
        assertNull(AppUpdateRules.digest(""));
    }

    @Test
    public void httpErrorWordingDistinguishesStages() {
        assertEquals("更新源上还没有可用的正式版本（404）", AppUpdateRules.httpMessage(404, false, "x"));
        assertEquals("更新源限流（403），请稍后再试", AppUpdateRules.httpMessage(403, false, "x"));
        assertEquals("更新源返回 HTTP 500", AppUpdateRules.httpMessage(500, false, "x"));
        assertEquals("安装包下载失败（HTTP 404）", AppUpdateRules.httpMessage(404, true, "x"));
        assertEquals("安装包下载失败（HTTP 503）", AppUpdateRules.httpMessage(503, true, "x"));
    }
}
