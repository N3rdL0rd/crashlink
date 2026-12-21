class SwitchEnumParams {
    static function main() {
        switch (ColourP.Red(1)) {
            case Red(v): Sys.println("r" + v);
            case Green(v): Sys.println("g" + v);
            case Blue: Sys.println("b");
        }
        switch (ColourP.Blue) {
            case Red(v): Sys.println("r" + v);
            case Green(v): Sys.println("g" + v);
            case Blue: Sys.println("blue");
        }
    }
}
enum ColourP {
    Red(v:Int); Green(v:Int); Blue;
}
