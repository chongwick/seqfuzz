class Animal
  attr_accessor :name
  SOUND = "..."
  @@count = 0

  def initialize(name)
    @name = name
    @@count += 1
  end

  def self.count
    @@count
  end

  def speak
    "#{name} says #{SOUND}"
  end

  def ==(other)
    name == other.name
  end

  private

  def secret
    1
  end
end

class Dog < Animal
  def initialize(name, tricks = 0)
    super(name)
    @tricks = tricks
  end

  def speak
    super + "!"
  end
end

dog = Dog.new("rex", 2)
dog.name = "max"
dog.name += "y"
puts dog.speak, Animal.count, dog == Animal.new("maxy")
