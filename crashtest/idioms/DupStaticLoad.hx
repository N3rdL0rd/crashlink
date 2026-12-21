class DupStaticLoad {
    static var v:Int = 0;
    static function main() {
        DupStaticLoad.v = 7;
        Sys.println(DupStaticLoad.v + DupStaticLoad.v);
        Sys.println(DupStaticLoad.v * DupStaticLoad.v);
    }
}
