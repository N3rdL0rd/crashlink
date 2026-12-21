class SwitchBoolArms {
    static function main() {
        var t = true; var f = false;
        switch (t) { case true: Sys.println("T"); case false: Sys.println("F"); }
        switch (f) { case true: Sys.println("T"); case false: Sys.println("F"); }
    }
}
