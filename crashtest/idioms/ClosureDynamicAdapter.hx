class ClosureDynamicAdapter {
    static inline function compute(x:Int):Int return x * 2;
    static function main() {
        var f:Void->Dynamic = function() return ClosureDynamicAdapter.compute(21);
        Sys.println(cast(f(), Int));
    }
}
