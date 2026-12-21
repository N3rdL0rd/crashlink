class FinallyReturn {
    static function f(ok:Bool):Int {
        var r = 0;
        try {
            if (!ok) throw "x";
            r = 1;
        } catch (e:Dynamic) {
            r = 2;
        }
        Sys.println("fin" + r);
        return r;
    }
    static function main() {
        Sys.println(FinallyReturn.f(true));
        Sys.println(FinallyReturn.f(false));
    }
}
