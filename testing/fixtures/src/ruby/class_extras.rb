class Shape
  include Comparable
  TABLE = [1, 2].map { |v| v * 2 }

  class Corner
    def degrees
      90
    end
  end

  class << self
    def make
      new
    end
  end

  def corner
    Corner.new
  end

  alias angle corner
end
p Shape.make.corner.degrees, Shape::TABLE, Shape::Corner.new.degrees
Oops = Class.new(StandardError)
begin
  raise Oops, "x"
rescue Oops => e
  p e
end
