class StringOps {
    static function main() {
        var s = "Hello World";
        Sys.println(s.toLowerCase());
        Sys.println(s.substring(0, 5));
        Sys.println(s.indexOf("World"));
        Sys.println(s.split(" ").length);
        Sys.println(s.charAt(0));
        Sys.println(s.charCodeAt(1));
        Sys.println(s.length);
    }
}
