library ieee;
use ieee.std_logic_1164.all;

entity reg is
    port(clk : in std_ulogic; a, b : in std_ulogic; q : out std_ulogic);
end reg;

architecture rtl of reg is
begin
    process(clk)
    begin
        if rising_edge(clk) then
            q <= a and b;
        end if;
    end process;
end rtl;
