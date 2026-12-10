class Room { public var id:Int; public function new(i:Int) { id = i; } }

class Builder {
	public function new() {}

	public function build(n:Int):Int {
		var rooms:Array<Room> = [];
		var cells:Array<Bool> = [];
		if (n > 0) cells[n - 1] = false;
		for (i in 0...cells.length) cells[i] = false;
		rooms[0] = new Room(1);
		this.remove(n, rooms, cells, true);
		this.fill(new Room(2), n, cells, rooms);
		return cells.length + rooms.length;
	}

	public function remove(n:Int, rooms:Array<Room>, cells:Array<Bool>, err:Bool):Void {
		for (i in 0...cells.length) if (cells[i]) rooms[0].id++;
		cells[0] = true;
	}

	public function fill(r:Room, n:Int, cells:Array<Bool>, rooms:Array<Room>):Void {
		rooms[r.id] = r;
		cells[0] = true;
		this.mark(n, cells);
	}

	public function mark(n:Int, cells:Array<Bool>):Void { cells[n] = true; }
}

class Sub extends Builder {
	override public function remove(n:Int, rooms:Array<Room>, cells:Array<Bool>, err:Bool):Void {
		super.remove(n, rooms, cells, err);
		cells[1] = false;
	}
}

class FuzzVirtualCallArrays {
	static function main() {
		Sys.println(new Sub().build(3));
	}
}
