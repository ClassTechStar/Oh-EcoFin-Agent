package club.oh.ecofin.agent;

import android.content.ContentResolver;
import android.content.Context;
import android.content.Intent;
import android.database.Cursor;
import android.net.Uri;
import android.provider.OpenableColumns;

import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.lang.ref.WeakReference;
import java.nio.charset.StandardCharsets;
import java.util.Base64;

/**
 * 分享接收（方案 §5）：冷启动读 intent、运行时监听新分享（onNewIntent）。
 *
 * 与 duoduo app.dart 的冷/热双路径同构：
 *  - 冷启动：MainActivity.onCreate 调 {@link #receive} 后前端 getPending() 取走；
 *  - 热启动：MainActivity.onNewIntent 调 {@link #receive}，插件实例在则 notifyListeners("share")。
 *
 * 只接受与 AndroidManifest 同源的 MIME（text/plain、application/pdf、text/markdown）；
 * PDF 以 base64 交给前端转 File 走同一上传通道（后端只走文本层，不做 OCR）。
 */
@CapacitorPlugin(name = "ShareIntent")
public class ShareIntentPlugin extends Plugin {
    /** 一次分享文本上限（字符）与 PDF 上限（字节）：超限直接拒绝，不静默截断。 */
    private static final int MAX_TEXT_CHARS = 200_000;
    private static final long MAX_FILE_BYTES = 20L * 1024 * 1024;

    private static JSObject pending;
    private static WeakReference<ShareIntentPlugin> instanceRef = new WeakReference<>(null);

    @Override
    public void load() {
        instanceRef = new WeakReference<>(this);
        if (pending != null) {
            notifyListeners("share", pending);
        }
    }

    /** MainActivity 在 onCreate / onNewIntent 调用：解析分享内容并暂存。 */
    public static void receive(Context context, Intent intent) {
        if (context == null || intent == null) {
            return;
        }
        String action = intent.getAction();
        if (!Intent.ACTION_SEND.equals(action) && !Intent.ACTION_SEND_MULTIPLE.equals(action)) {
            return;
        }
        JSObject payload;
        try {
            payload = parse(context, intent);
        } catch (Exception e) {
            payload = new JSObject();
            payload.put("pending", false);
            payload.put("error", e.getClass().getSimpleName() + ": " + e.getMessage());
        }
        pending = payload;
        ShareIntentPlugin plugin = instanceRef.get();
        if (plugin != null && payload.optBoolean("pending", false)) {
            plugin.notifyListeners("share", payload);
        }
    }

    @SuppressWarnings("deprecation")
    private static JSObject parse(Context context, Intent intent) throws Exception {
        String mime = intent.getType() == null ? "" : intent.getType();
        CharSequence text = intent.getCharSequenceExtra(Intent.EXTRA_TEXT);
        if (text != null && !text.toString().isEmpty()) {
            if (text.length() > MAX_TEXT_CHARS) {
                throw new IllegalArgumentException("分享文本超过上限");
            }
            JSObject out = new JSObject();
            out.put("pending", true);
            out.put("kind", "text");
            out.put("name", "分享.txt");
            out.put("mime", mime.isEmpty() ? "text/plain" : mime);
            out.put("text", text.toString());
            return out;
        }
        Uri uri = null;
        if (intent.getParcelableExtra(Intent.EXTRA_STREAM) instanceof Uri) {
            uri = intent.getParcelableExtra(Intent.EXTRA_STREAM);
        } else if (intent.getParcelableExtra(Intent.EXTRA_STREAM) instanceof java.util.ArrayList) {
            // ACTION_SEND_MULTIPLE：多文件分享取第一个（导入页只预填一份，其余可再上传）
            java.util.ArrayList<Uri> list = intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM);
            if (list != null && !list.isEmpty()) {
                uri = list.get(0);
            }
        } else if (intent.getData() != null) {
            uri = intent.getData();
        }
        if (uri == null) {
            JSObject out = new JSObject();
            out.put("pending", false);
            return out;
        }
        return readUri(context, uri, mime);
    }

    private static JSObject readUri(Context context, Uri uri, String intentMime) throws Exception {
        ContentResolver resolver = context.getContentResolver();
        String mime = resolver.getType(uri);
        if (mime == null || mime.isEmpty()) {
            mime = intentMime;
        }
        String name = displayName(resolver, uri);
        JSObject out = new JSObject();
        byte[] bytes = readAll(resolver, uri, MAX_FILE_BYTES);
        if ("application/pdf".equals(mime)) {
            out.put("pending", true);
            out.put("kind", "file");
            out.put("name", name.isEmpty() ? "分享.pdf" : name);
            out.put("mime", mime);
            out.put("base64", Base64.getEncoder().encodeToString(bytes));
            return out;
        }
        // text/plain、text/markdown 与 HTML 统一按 UTF-8 文本交给后端按页保存
        if (mime.startsWith("text/")) {
            String body = new String(bytes, StandardCharsets.UTF_8);
            if (body.length() > MAX_TEXT_CHARS) {
                throw new IllegalArgumentException("分享文本超过上限");
            }
            out.put("pending", true);
            out.put("kind", "text");
            out.put("name", name.isEmpty() ? "分享.txt" : name);
            out.put("mime", mime);
            out.put("text", body);
            return out;
        }
        out.put("pending", false);
        out.put("error", "不支持的分享类型: " + mime);
        return out;
    }

    private static String displayName(ContentResolver resolver, Uri uri) {
        try (Cursor cursor = resolver.query(uri, null, null, null, null)) {
            if (cursor != null && cursor.moveToFirst()) {
                int index = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME);
                if (index >= 0) {
                    String value = cursor.getString(index);
                    if (value != null && !value.isEmpty()) {
                        return value;
                    }
                }
            }
        } catch (Exception ignored) {
            // 取不到文件名时用默认名，不影响导入
        }
        return "";
    }

    private static byte[] readAll(ContentResolver resolver, Uri uri, long limit) throws Exception {
        try (InputStream in = resolver.openInputStream(uri)) {
            if (in == null) {
                throw new IllegalStateException("无法读取分享内容");
            }
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] chunk = new byte[64 * 1024];
            long total = 0;
            int read;
            while ((read = in.read(chunk)) > 0) {
                total += read;
                if (total > limit) {
                    throw new IllegalArgumentException("分享文件超过上限");
                }
                out.write(chunk, 0, read);
            }
            return out.toByteArray();
        }
    }

    @PluginMethod
    public void getPending(PluginCall call) {
        JSObject out = new JSObject();
        if (pending == null) {
            out.put("pending", false);
        } else {
            out.put("pending", true);
            out.put("payload", pending);
        }
        call.resolve(out);
    }

    @PluginMethod
    public void clear(PluginCall call) {
        pending = null;
        JSObject out = new JSObject();
        out.put("ok", true);
        call.resolve(out);
    }
}
