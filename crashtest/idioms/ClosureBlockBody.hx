class ClosureBlockBody {
    static function make(n:Int):Void->Int {
        var count = 0;
        return function() { count++; return n * count; };
    }
    static function main() {
        var f = ClosureBlockBody.make(3);
        Sys.println(f());
        Sys.println(f());
    }
}
