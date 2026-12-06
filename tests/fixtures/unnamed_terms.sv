module reg_sv(input logic clk, a, b, output logic q);
  always_ff @(posedge clk) q <= a & b;
endmodule
