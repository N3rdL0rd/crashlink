class LabeledBreak {
    static function main() {
        var done = false;
        for (i in 0...3) {
            for (j in 0...3) {
                if (j == 1) { done = true; break; }
                Sys.println(i + ":" + j);
            }
            if (done) break;
        }
        Sys.println("done");
    }
}
