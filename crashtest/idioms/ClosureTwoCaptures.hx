class ClosureTwoCaptures {
    static function make(a:Int, b:Int):Void->Int {
        return function() return a + b;
    }
    static function main() {
        var f = ClosureTwoCaptures.make(3, 4);
        Sys.println(f());
        Sys.println(f());
    }
}
