module src_top (
  input  logic       clk, rst_n, set_n,
  input  logic [3:0] a, b, c,
  input  logic [2:0] addr,
  output logic [3:0] y, z, q, sr,
  output logic [7:0] rom_o,
  output logic [1:0] p
);
  logic [3:0] n;
  logic [7:0] rom [0:7];
  initial $readmemh("source_lookup.hex", rom);
  assign rom_o = rom[addr];
  assign y = (a & b)
           | (c ^ a)
           | {4{addr[0]}};
  assign n[2:1] = a[1:0];
  assign n[3] = 1'b0;
  assign n[0] = 1'b0;
  assign z = n;

  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n)
      q <= '0;
    else
      q <= a + b;

  always_ff @(posedge clk or negedge rst_n or negedge set_n)
    if (!rst_n)      sr <= '0;
    else if (!set_n) sr <= '1;
    else             sr <= c;

  for (genvar i = 0; i < 2; i++) begin : g
    src_leaf u_leaf (.i(a[i]), .o(p[i]));
  end
endmodule

module src_leaf (input logic i, output logic o);
  assign o = ~i;
endmodule
