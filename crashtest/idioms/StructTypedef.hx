typedef Pair = { x:Int, y:Int }

class StructTypedef {
    static function sum(p:Pair):Int return p.x + p.y;
    static function mk(a:Int, b:Int):Pair return { x: a, y: b };
    static function main() {
        var p:Pair = { x: 1, y: 2 };
        Sys.println(sum(p));
        Sys.println(mk(5, 6).x);
    }
}
