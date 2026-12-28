package com.peter.arm64;
import android.app.Activity; import android.os.Bundle; import android.util.Log; import android.widget.TextView;
public class MainActivity extends Activity {
    public static native int nativeAdd(int a, int b);
    public static native long nativeMix(long j, double d, String s);
    public static int callback(int x) { return x + 1; }
    @Override protected void onCreate(Bundle s) {
        super.onCreate(s);
        String msg;
        try {
            System.loadLibrary("peterarm64");
            int r = nativeAdd(20, 22);
            msg = "ARM64 nativeAdd(20,22)=" + r + (r == 47 ? " PASS" : " FAIL");
        } catch (Throwable t) { msg = "ARM64 FAIL " + t; }
        TextView tv = new TextView(this); tv.setText(msg); tv.setTextSize(28); setContentView(tv);
        Log.i("PeterArm64", msg);
    }
}
