enum Colour {
    Red; Green; Blue;
}

class SwitchEnum {
    static function name(c:Colour):String {
        switch (c) {
            case Red: return "red";
            case Green: return "green";
            case Blue: return "blue";
        }
    }
    static function main() {
        Sys.println(name(Red));
        Sys.println(name(Green));
        Sys.println(name(Blue));
    }
}
