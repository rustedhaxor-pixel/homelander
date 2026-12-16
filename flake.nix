{
  description = "homelander: Arch/Manjaro to Nix + Home Manager migration toolkit";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs =
    { nixpkgs, ... }:
    let
      system = "x86_64-linux";
      pkgs = nixpkgs.legacyPackages.${system};
    in
    {
      packages.${system}.default = pkgs.python3Packages.buildPythonApplication {
        pname = "homelander";
        version = "0.1.0";
        pyproject = true;
        src = ./.;
        build-system = [ pkgs.python3Packages.setuptools ];
        dependencies = [ pkgs.python3Packages.textual ];
        doCheck = false;
      };

      devShells.${system}.default = pkgs.mkShell {
        packages = with pkgs; [
          python3
          python3Packages.textual
          python3Packages.pytest
          shellcheck
          bats
          just
        ];
      };

      formatter.${system} = pkgs.nixfmt;
    };
}
