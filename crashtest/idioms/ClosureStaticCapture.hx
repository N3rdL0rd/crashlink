class ClosureStaticCapture {
    static var base:Int = 0;
    static function make():Void->Int return function() return base + 1;
    static function main() {
        ClosureStaticCapture.base = 7;
        var f = ClosureStaticCapture.make();
        Sys.println(f());
        ClosureStaticCapture.base = 9;
        Sys.println(f());
    }
}
