class SwitchValue {
    static function f(n:Int):Int {
        var r:Int = -1;
        switch (n) {
            case 1: r = 10;
            case 2: r = 20;
            case 3: r = 30;
            default: if (r == -1) r = 0;
        }
        return r * 2;
    }
    static function main() {
        Sys.println(f(2));
        Sys.println(f(9));
        Sys.println(f(1));
    }
}
