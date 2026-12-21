class SwitchFallthroughValue {
    static function f(x:Int):Int {
        var r = 0;
        switch (x) {
            case 1:
            case 2: r = 20;
            case 3:
            case 4:
            case 5: r = 50;
            default: r += x;
        }
        return r;
    }
    static function main() {
        Sys.println(f(1));
        Sys.println(f(2));
        Sys.println(f(5));
        Sys.println(f(9));
    }
}
