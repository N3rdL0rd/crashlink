class CastOps {
    static function main() {
        var d:Dynamic = 5;
        Sys.println(cast(d, Int) + 1);
        var e:Dynamic = "hi";
        Sys.println(cast(e, String));
        Sys.println(cast(3.7, Int));
        Sys.println(cast(3, Float));
        var arr = [1, 2];
        var da:Dynamic = arr;
        var back:Array<Int> = cast da;
        Sys.println(back.length + back[0]);
        var s:Dynamic = "42";
        try {
            var i:Int = cast s;
            Sys.println(i);
        } catch (err:Dynamic) {
            Sys.println("castfail");
        }
        var n:Dynamic = null;
        var ni:Null<Int> = cast n;
        Sys.println(ni == null);
        var o:Dynamic = { x: 1 };
        Sys.println(cast(o.x, Int));
    }
}
