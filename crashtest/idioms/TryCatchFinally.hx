class TryCatchFinally {
    static function main() {
        var after = "start";
        try {
            throw "err";
        } catch (e:Dynamic) {
            after = "caught " + e;
        }
        Sys.println(after);
        Sys.println("after");
        try {
            Sys.println("in try");
        } catch (e:Dynamic) {
            Sys.println("never");
        }
    }
}
