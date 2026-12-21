typedef NPair = { a:Int, b:Int }

class NestedTypedef {
    static function sum(p:NPair):Int return p.a + p.b;
    static function mk(x:Int, y:Int):NPair return { a: x, b: y };
    static function main() {
        var p:NPair = { a: 1, b: 2 };
        Sys.println(sum(p));
        Sys.println(mk(3, 4).a);
    }
}
