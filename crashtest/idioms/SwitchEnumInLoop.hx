class SwitchEnumInLoop {
    static function name(c:SE):String {
        switch (c) {
            case SE.C1: return "c1";
            case SE.C2: return "c2";
            case SE.C3: return "c3";
        }
        return "?";
    }
    static function main() {
        var cs = [SE.C1, SE.C2, SE.C3, SE.C1];
        for (c in cs) Sys.println(SwitchEnumInLoop.name(c));
    }
}
enum SE { C1; C2; C3; }
