class PrivateInterfaceImpl {
    static function main() {
        var w:IWorker = new WorkerImpl();
        Sys.println(w.work(21));
        Sys.println(w.work(1));
    }
}
private interface IWorker {
    public function work(x:Int):Int;
}
class WorkerImpl implements IWorker {
    public function new() {}
    public function work(x:Int):Int return x + 1;
}
