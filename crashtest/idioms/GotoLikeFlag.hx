class GotoLikeFlag {
    static function main() {
        var done = false;
        var i = 0;
        while (!done) {
            i++;
            if (i >= 5) done = true;
        }
        Sys.println(i);
    }
}
