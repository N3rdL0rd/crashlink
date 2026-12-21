class ModuleTypesSameFile {
    static function main() {
        var a = ModA.make(2);
        var b = ModB.make(3);
        Sys.println(a + b);
        var c = new ModC(4);
        Sys.println(c.get());
    }
}
class ModA {
    public static function make(x:Int):Int return x * 10;
}
class ModB {
    public static function make(x:Int):Int return x * 100;
}
class ModC {
    var v:Int;
    public function new(x:Int) { v = x; }
    public function get():Int return v + 1;
}
