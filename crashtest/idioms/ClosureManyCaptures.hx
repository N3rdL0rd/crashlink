class ClosureManyCaptures {
    static function make(a:Int, b:Int, c:Int, d:Int, e:Int):Void->Int {
        return function() return a + b * c - d + e;
    }
    static function main() {
        var f = ClosureManyCaptures.make(1, 2, 3, 4, 5);
        Sys.println(f());
    }
}
