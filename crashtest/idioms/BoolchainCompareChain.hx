class BoolchainCompareChain {
    static function f(a:Int, b:Int, c:Int, d:Int):Bool return a < b && b < c && c < d;
    static function main() {
        Sys.println(BoolchainCompareChain.f(5, 3, 8, 1));
        Sys.println(BoolchainCompareChain.f(1, 3, 8, 9));
    }
}
