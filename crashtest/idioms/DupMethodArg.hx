class DupMethodArg {
    static function f(a:Int, b:Int):Int return a * 10 + b;
    static function main() {
        var p = new C(5);
        Sys.println(f(p.x, p.x));
        Sys.println(f(p.x + 1, p.x));
        Sys.println(f(p.x, p.x + 1));
    }
}
class C {
    public var x:Int;
    public function new(v:Int) { x = v; }
}
