class DynFuncParam {
    static function run(?f:Void->Int):Void {
        Sys.println(f == null ? "null" : "" + f());
    }
    static function main() {
        DynFuncParam.run(function() return 5);
        DynFuncParam.run(null);
    }
}
