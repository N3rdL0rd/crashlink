class ExceptionCustom {
    static function fail():Void throw new MyError("boom");
    static function main() {
        try {
            fail();
        } catch (e:MyError) {
            Sys.println("myerr " + e.msg);
        } catch (e:Dynamic) {
            Sys.println("other");
        }
        try {
            throw new MyError("second");
        } catch (e:MyError) {
            Sys.println(e.msg);
        }
    }
}
class MyError {
    public var msg:String;
    public function new(m:String) { msg = m; }
}
