class ArrayString {
    static function main() {
        var a = ["a", "b", "c"];
        a.push("d");
        Sys.println(a.join("-"));
        Sys.println(a.pop());
        Sys.println(a.length);
    }
}
