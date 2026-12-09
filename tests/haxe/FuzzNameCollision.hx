typedef Pt0 = {id:Int, depth:Bool, ratio:Float, w:Float};

typedef Pt1 = Pt0 & {count:Int, ?x:Bool};

typedef Pt2 = {id:Int, depth:Bool, ratio:Float, w:Float, y:Float};

typedef Pt3 = {var count:Pt2; var flag:String; var y:Int;};

class FuzzNameCollision {
	public static function hxsInt64(v:Int):haxe.Int64 return haxe.Int64.ofInt(v);
	public static function hxsMake64(h:Int, l:Int):haxe.Int64 return haxe.Int64.make(h, l);
	public static function showAnon0(p:Pt0):String {
		return "{id=" + Std.string(p.id) + ", depth=" + Std.string(p.depth) + ", ratio=" + Std.string(p.ratio) + ", w=" + Std.string(p.w) + "}";
	}
	public static function showAnon1(p:Pt1):String {
		return "{id=" + Std.string(p.id) + ", depth=" + Std.string(p.depth) + ", ratio=" + Std.string(p.ratio) + ", w=" + Std.string(p.w) + ", count=" + Std.string(p.count) + ", x=" + (p.x == null ? "null" : Std.string(p.x)) + "}";
	}
	public static function showAnon2(p:Pt2):String {
		return "{id=" + Std.string(p.id) + ", depth=" + Std.string(p.depth) + ", ratio=" + Std.string(p.ratio) + ", w=" + Std.string(p.w) + ", y=" + Std.string(p.y) + "}";
	}
	public static function showAnon3(p:Pt3):String {
		return "{count=" + FuzzNameCollision.showAnon2(p.count) + ", flag=" + Std.string(p.flag) + ", y=" + Std.string(p.y) + "}";
	}
	static function main() {
		try {
			if ((true ? false : false)) {
				Sys.println(FuzzNameCollision.showAnon0((true ? ({w: 100.0, id: 0x10, ratio: (-0.001), depth: false}) : ({id: 7, w: 100.0, ratio: 0.5, depth: true}))));
			} else if (false) {
				final v0:Pt1 = (if (false) ({ratio: 3.14159, id: (-7), w: 0.0, depth: true, x: true, count: 1000}) else ({depth: false, count: 3, x: false, ratio: (-1.0), id: 0x10, w: 100.0}));
				Sys.println(Std.string(("Zed" + (-10))));
				var wide0:Pt1 = v0;
				var narrow0:Pt0 = wide0;
				Sys.println(FuzzNameCollision.showAnon0(narrow0));
				var wide1:Pt2 = ({w: narrow0.w, id: (((wide0 : Dynamic).id) : Int), ratio: narrow0.ratio, depth: ((v0.x != null ? v0.x : narrow0.depth) : Bool), y: wide0.w});
				var narrow1:Pt0 = wide1;
				Sys.println(FuzzNameCollision.showAnon0(narrow1));
			} else {
				Sys.println(Std.string((switch ("q\"uote") { case "hello", "a": ""; case "": "hello"; default: "\\"; })));
			}
			if ((if (true) true else false)) {
				Sys.println(FuzzNameCollision.showAnon1(({id: (-100), count: (-255), ratio: 0.5, depth: true, w: (-100.0)})));
			} else if ((new EReg("[a-c]+", "")).match("\\")) {
				var v1 = ("\\" + "\\");
				Sys.println(FuzzNameCollision.showAnon1(({w: 1.5, depth: true, count: 0xff, id: (-0x7fffffff), ratio: 0.001})));
			} else {
				var wide2:Pt2 = (false ? ({y: 0.001, ratio: 2.25, w: 2.5e-2, depth: true, id: 1000}) : ({ratio: 2.25, w: 1.0, y: 0.001, depth: true, id: 123456}));
				var narrow2:Pt0 = wide2;
				Sys.println(FuzzNameCollision.showAnon0(narrow2));
				var v2:Pt2 = wide2;
				Sys.println(Std.string(Math.ceil(Math.sqrt(Math.abs(wide2.y)))));
				narrow2.ratio += Math.log(Math.abs(100.0) + 1);
			}
			var wide3:Pt2 = ({depth: false, id: 0x10, w: 2.25, y: 100.0, ratio: 2.25});
			var narrow3:Pt0 = wide3;
			Sys.println(FuzzNameCollision.showAnon0(narrow3));
			Sys.println(Std.string(((-3) % 7)));
			wide3 = ({depth: narrow3.depth, ratio: wide3.y, w: (((wide3 : Dynamic).y) : Float), y: 1.0, id: (((wide3 : Dynamic).id) : Int)});
			if ((~/l+/i).match("Zed")) {
				var v3 = (if (wide3.depth) narrow3.id else (((wide3 : Dynamic).id) : Int));
				var v4:Float = Math.cos(wide3.w);
			} else {
				wide3 = ({y: (((narrow3 : Dynamic).ratio) : Float), id: wide3.id, ratio: narrow3.w, w: wide3.y, depth: narrow3.depth});
				Sys.println(FuzzNameCollision.showAnon0((narrow3.depth ? wide3 : narrow3)));
				final v5:Pt1 = (true ? ({w: narrow3.w, count: wide3.id, depth: narrow3.depth, x: wide3.depth, ratio: wide3.w, id: wide3.id}) : ({ratio: wide3.y, x: (((wide3 : Dynamic).depth) : Bool), w: wide3.y, id: 0x7fffffff, depth: (((narrow3 : Dynamic).depth) : Bool), count: 0x7fffffff}));
				Sys.println(FuzzNameCollision.showAnon0(narrow3));
			}
			if ((haxe.Int64.compare(FuzzNameCollision.hxsMake64((-0), (((narrow3 : Dynamic).id) : Int)), haxe.Int64.parseString("0")) < 0)) {
				final v6:Int = (~narrow3.id);
				wide3 = ({ratio: narrow3.w, y: narrow3.w, w: (((wide3 : Dynamic).w) : Float), depth: wide3.depth, id: narrow3.id});
				var dyn0:Dynamic = wide3;
				dyn0.depth = (narrow3.depth && wide3.depth);
				Sys.println(Std.string(wide3.depth));
				wide3 = ({depth: wide3.depth, y: wide3.ratio, w: 0.5, id: 0xff, ratio: wide3.ratio});
			} else {
				var dyn1:Dynamic = narrow3;
				dyn1.id = (if (false) narrow3.id else narrow3.id);
				Sys.println(Std.string(narrow3.id));
				var dyn2:Dynamic = narrow3;
				dyn2.depth = true;
				Sys.println(Std.string(narrow3.depth));
			}
			if (Math.isNaN(Math.sqrt(1.5))) {
				var v7:Pt2 = wide3;
			} else {
				Sys.println(Std.string(wide3.depth));
				var wide4:Pt2 = (if (false) wide3 else wide3);
				var narrow4:Pt0 = wide4;
				Sys.println(FuzzNameCollision.showAnon0(narrow4));
				Sys.println(Std.string((- wide4.w)));
			}
			Sys.println(FuzzNameCollision.showAnon0(narrow3));
			var wide5:Pt2 = ((wide3 : Dynamic) : Pt2);
			var narrow5:Pt0 = wide5;
			Sys.println(FuzzNameCollision.showAnon0(narrow5));
			var v8:Pt2 = ({y: (((wide3 : Dynamic).ratio) : Float), w: wide5.w, depth: true, ratio: 3.14159, id: narrow5.id});
		} catch (e:Dynamic) {
			Sys.println("uncaught: " + Std.string(e));
		}
	}
}
