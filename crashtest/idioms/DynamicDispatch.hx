class DynamicDispatch {
    static function main() {
        var d:Dynamic = { v: 5 };
        Sys.println(d.v);
        d.w = 10;
        Sys.println(d.w);
        var f:Dynamic = function() return 3;
        Sys.println(cast(f(), Int));
    }
}
