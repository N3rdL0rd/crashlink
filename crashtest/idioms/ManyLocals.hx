class ManyLocals {
    static function main() {
        var a=1; var b=2; var c=3; var d=4; var e=5;
        Sys.println(a+b+c+d+e);
        var f=a*b; var g=c*d; var h=e-f-g;
        Sys.println(f+" "+g+" "+h);
    }
}
