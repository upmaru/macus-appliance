# The number of the user and of the group of each service with state on the data disk.
# Files there carry only numbers, and they outlive every root.
#
# Never change or remove a line, also when an image no longer has that service. Then a
# number can never get another name: evaluation refuses one that two names have. NixOS
# itself uses fixed numbers below 400.
{
  exos = 449;
  exos-incus = 450;
}
