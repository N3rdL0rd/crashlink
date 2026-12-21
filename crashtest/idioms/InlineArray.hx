class InlineArray {
    static inline function total(a:Array<Int>):Int {
        var s = 0;
        for (v in a) s += v;
        return s;
    }
    static function main() {
        var a = [1, 2, 3];
        Sys.println(InlineArray.total(a));
        Sys.println(InlineArray.total([5, -1]));
    }
}
