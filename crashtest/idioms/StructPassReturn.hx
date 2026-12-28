class StructPassReturn {
    static function mk(a:Int, b:Int):{x:Int, y:Int} return { x: a, y: b };
    static function sum(p:{x:Int, y:Int}):Int return p.x + p.y;
    static function main() {
        var p = StructPassReturn.mk(3, 4);
        Sys.println(StructPassReturn.sum(p));
        Sys.println(StructPassReturn.sum(StructPassReturn.mk(1, 1)));
    }
}
