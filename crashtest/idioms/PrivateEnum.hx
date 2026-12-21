class PrivateEnum {
    static function name(e:PrivE):String {
        switch (e) {
            case PrivE.A: return "a";
            case PrivE.B: return "b";
            case PrivE.C: return "c";
        }
    }
    static function main() {
        Sys.println(name(PrivE.A));
        Sys.println(name(PrivE.B));
        Sys.println(name(PrivE.C));
    }
}
private enum PrivE { A; B; C; }
