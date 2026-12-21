class SwitchManyCases {
    static function f(x:Int):String {
        switch (x) {
            case 0: return "z";
            case 1: return "o";
            case 2: return "t";
            case 3: return "h";
            case 4: return "f";
            case 5: return "v";
            case 6: return "s";
            case 7: return "e";
            case 8: return "n";
            case 9: return "i";
            default: return "?";
        }
    }
    static function main() {
        for (i in 0...12) Sys.println(SwitchManyCases.f(i));
    }
}
