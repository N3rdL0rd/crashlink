class TryTypedCatch {
    static function fail(x:Dynamic):Void throw x;
    static function main() {
        try {
            TryTypedCatch.fail(1);
        } catch (e:Int) {
            Sys.println("int " + e);
        } catch (e:Dynamic) {
            Sys.println("dyn");
        }
        try {
            TryTypedCatch.fail(2.5);
        } catch (e:Float) {
            Sys.println("float " + e);
        } catch (e:Dynamic) {
            Sys.println("dyn2");
        }
    }
}
