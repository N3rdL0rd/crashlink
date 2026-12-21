class PrivateBaseClass {
    static function main() {
        var d = new PrivateBaseChild(3);
        Sys.println(d.describe());
        var e = new PrivateBaseChild(4);
        Sys.println(e.describe());
    }
}
private class PrivateBase {
    public var v:Int;
    public function new(x:Int) { v = x; }
    public function describe():String return "base" + v;
}
class PrivateBaseChild extends PrivateBase {
    public function new(x:Int) { super(x); }
    override public function describe():String return "child" + v;
}
