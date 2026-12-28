class ClosureArg {
    static function each(a:Array<Int>, f:Int->Void):Void {
        for (v in a) f(v);
    }
    static function main() {
        ClosureArg.each([1, 2, 3], function(x:Int) Sys.println(x * 2));
        ClosureArg.each([10], function(x:Int) Sys.println(x + 1));
    }
}
