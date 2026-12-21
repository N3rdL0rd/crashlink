class ClosureCaptureStruct {
    static function main() {
        var c = new C(2, 3);
        Sys.println(c.f());
        Sys.println(c.f());
    }
}
class C {
    var a:Int; var b:Int;
    public var f:Void->Int;
    public function new(x:Int, y:Int) {
        a = x; b = y;
        f = function() return a * b;
    }
}
