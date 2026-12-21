class InlineTry {
    static inline function safe(a:Int, b:Int):Float {
        try { return a / b; } catch (e:Dynamic) { return -1.0; }
    }
    static function main() {
        Sys.println(safe(10, 2));
        Sys.println(safe(10, 0));
        Sys.println(safe(7, 2));
    }
}
