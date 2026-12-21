package club.oh.ecofin.agent;

import android.content.Intent;
import android.os.Bundle;
import android.util.Log;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;
import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {

    private static final String TAG = "OhEcoFinAgent";

    @Override
    public void onCreate(Bundle savedInstanceState) {
        // 应用内自更新（GitHub Release 检查 → APK 下载 → 系统安装器）；须在 super.onCreate 之前注册
        registerPlugin(AppUpdatePlugin.class);
        // 分享接收（方案 §5）：冷启动读 intent → 插件暂存，前端 getPending() 取走
        registerPlugin(ShareIntentPlugin.class);
        startEmbeddedBackend();
        super.onCreate(savedInstanceState);
        ShareIntentPlugin.receive(getApplicationContext(), getIntent());
    }

    /** 热启动：应用已在运行时从微信等分享过来 → 插件 notifyListeners("share")。 */
    @Override
    public void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        ShareIntentPlugin.receive(getApplicationContext(), intent);
    }

    /**
     * 启动内嵌 Python 后端（独立线程，异步）。
     *
     * 注意：Chaquopy 的 callAttr(name, ...) 会立即调用，因此必须先 get() 取
     * 函数引用，再由工作线程 call()——run_server 内部 uvicorn 永不返回，
     * 若在主线程 callAttr 会卡死 UI 并触发 NetworkOnMainThread/ANR。
     * 冷启动窗口（Python 解压 + pandas 导入，约 10~40s）由前端 AppShell 的
     * health 轮询覆盖；后端失败不崩 App，用户仍可通过配对对话框连桌面端。
     */
    private void startEmbeddedBackend() {
        if (!Python.isStarted()) {
            Python.start(new AndroidPlatform(getApplicationContext()));
        }
        // Chaquopy 与 Android 共享同一 JVM：System property 直接互通
        System.setProperty("finagent.data",
                getApplicationContext().getFilesDir().getAbsolutePath());
        PyObject entry = Python.getInstance().getModule("backend.android_backend_entry");
        PyObject runServer = entry.get("run_server");
        Thread serverThread = new Thread(() -> {
            try {
                runServer.call();
            } catch (Throwable t) {
                Log.e(TAG, "embedded backend failed", t);
            }
        });
        serverThread.setName("finagent-uvicorn");
        serverThread.setDaemon(true);
        serverThread.start();
    }
}
