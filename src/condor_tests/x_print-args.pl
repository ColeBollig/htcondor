#! /usr/bin/env perl
##**************************************************************
##
## Copyright (C) 1990-2007, Condor Team, Computer Sciences Department,
## University of Wisconsin-Madison, WI.
## 
## Licensed under the Apache License, Version 2.0 (the "License"); you
## may not use this file except in compliance with the License.  You may
## obtain a copy of the License at
## 
##    http://www.apache.org/licenses/LICENSE-2.0
## 
## Unless required by applicable law or agreed to in writing, software
## distributed under the License is distributed on an "AS IS" BASIS,
## WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
## See the License for the specific language governing permissions and
## limitations under the License.
##
##**************************************************************



my $argcnt = $#ARGV;
my $thisarg = 0;
my $actualcount = ($argcnt + 1);
my $arg;

# STDDIAG (throwaway): record what perl thinks of its stdout
$| = 1;
my @diag = ();
push @diag, "fileno=" . (defined fileno(STDOUT) ? fileno(STDOUT) : "undef")
	. " -f=" . ((-f STDOUT) ? 1 : 0) . " -c=" . ((-c STDOUT) ? 1 : 0) . " -p=" . ((-p STDOUT) ? 1 : 0)
	. " -t=" . ((-t STDOUT) ? 1 : 0) . " stat=" . join(",", map { defined $_ ? $_ : "u" } (stat(STDOUT))[0,2,7])
	. " tell=" . tell(STDOUT) . " perl=$^V $^X";
while($thisarg <= $argcnt)
{
	$arg = $ARGV[$thisarg++];
	print "$arg\n" or push @diag, "print '$arg' FAILED errno=[$!] winerr=[$^E]";
}
my $sw = syswrite(STDOUT, "");
push @diag, "syswrite0=" . (defined $sw ? $sw : "undef errno=[$!] winerr=[$^E]");
if ($^O =~ /MSWin32/) {
	mkdir "C:/stddiag";
	if (open(my $dfh, ">", "C:/stddiag/pl-$ARGV[0]-$$.txt")) { print $dfh join("\n", @diag), "\n"; close($dfh); }
}
