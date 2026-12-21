class ArrayBounds {
    static function main() {
        var a = [1, 2, 3];
        Sys.println(a[a.length - 1]);
        try { Sys.println(a[a.length]); } catch (e:Dynamic) { Sys.println("oob"); }
        try { a[-1] = 0; } catch (e:Dynamic) { Sys.println("neg"); }
    }
}
