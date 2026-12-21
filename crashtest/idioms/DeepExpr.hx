class DeepExpr {
    static function main() {
        var a = 1; var b = 2; var c = 3;
        Sys.println((a + b) * c - (a * b) / c);
        Sys.println(((a + b) * (b + c)) / (a + c));
        Sys.println(a + b * c - a * b + c);
    }
}
