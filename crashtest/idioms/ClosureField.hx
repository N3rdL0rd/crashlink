class ClosureField {
    static function main() {
        var c = new C(5);
        Sys.println(c.apply());
        Sys.println(c.apply());
    }
}
class C {
    var base:Int;
    var f:Void->Int;
    public function new(b:Int) {
        base = b;
        f = function() return base * 2;
    }
    public function apply():Int return f();
}
