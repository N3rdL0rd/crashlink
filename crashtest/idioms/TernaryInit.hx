class TernaryInit {
    static function main() {
        var x:Int;
        if (Sys.args().length > 0) { x = 1; } else { x = 2; }
        Sys.println(x);
        var y:Int = Sys.args().length > 0 ? 10 : 20;
        Sys.println(y);
    }
}
