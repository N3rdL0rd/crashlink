enum EB { A(v:Int); B; }

class EnumBasic {
    static function name(e:EB):String {
        switch (e) {
            case A(v): return "a" + v;
            case B: return "b";
        }
    }
    static function main() {
        var e = EB.A(5);
        Sys.println(name(e));
        Sys.println(name(EB.B));
    }
}
