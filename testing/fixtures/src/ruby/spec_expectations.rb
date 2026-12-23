describe "Array#push" do
  before :each do
    ScratchPad.record []
  end

  ruby_version_is "3.0" do
    it "appends" do
      a = [1, 2]
      a.push(3).should == [1, 2, 3]
      a.should_not == [1]
      a.should.include?(3)
      a.should include(1, 2)
      a.first.should eql(1)
      a.first.should equal(1)
      a.should be_kind_of(Array)
      a.empty?.should be_false
      a[9].should be_nil
      ScratchPad << :done
      ScratchPad.recorded.should == [:done]
      -> { a.fetch(20) }.should raise_error(IndexError)
      -> { a.fetch(21) }.should.raise(IndexError) { |e| puts e.class }
      -> { a.fetch(0) }.should_not raise_error
      a.each { |x| x.should > 0 }
    end
  end
end
