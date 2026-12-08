import cardflow as c
D = [("4111 1111 1111 1111","4111111111111111"),("four one one one, one one one one","41111111"),
     ("double four triple five","44555"),("forty five twelve","4512"),("oh six","06"),
     ("4 1 1 1","4111"),("tree four to nine","3429"),("I want to pay for it","") ,("to","") ,
     ("it's five five five five for the card","5555"),("nine nine nein nein","9999"),("my card is 5555 5555","55555555"),
     ("one two free four","1234"),("Hello!","")]
bad = 0
for t, want in D:
    got = c.extract_digits(t)
    if got != want: bad += 1; print("DIGITS FAIL", repr(t), "->", repr(got), "want", repr(want))
E_ = [("June 28",("ok",6,2028)),("June 2028",("ok",6,2028)),("06/28",("ok",6,2028)),("6/2028",("ok",6,2028)),
      ("june twenty twenty eight",("ok",6,2028)),("zero six twenty eight",("ok",6,2028)),("six twenty-eight",("ok",6,2028)),
      ("0 6 2 8",("ok",6,2028)),("0628",("ok",6,2028)),("august twenty seven",("ok",8,2027)),("March",("need_year",3,None)),
      ("two thousand twenty nine, july",("ok",7,2029)),("January 2020",("past",1,2020)),("hello there",("none",None,None)),
      ("Thursday morning please",("none",None,None))]
for t, want in E_:
    got = c.parse_expiry(t)
    if got != want: bad += 1; print("EXPIRY FAIL", repr(t), "->", got, "want", want)

# flow: slow speaker, pauses, accent homophones
f = c.CardFlow(); f.on_agent_text("Please provide the card number.")
assert f.active
steps = [("4111", 0), ("1111", 0), ("one one", 0), ("one one one one one one", 1)]  # 16 digits at last step
for t, final in steps:
    d = f.on_user_text(t); 
    if final: assert d.respond and f.phase == "expiry", (d, f.state())
    else: assert not d.respond and d.grace, (t, d)
d = f.on_user_text("June"); assert not d.respond and d.grace and f.phase == "expiry"
d = f.on_user_text("twenty eight"); assert d.respond and f.phase == "cvv", (d, f.state())
d = f.on_user_text("one two"); assert not d.respond and d.grace
d = f.on_user_text("three"); assert d.respond and f.phase == "slot" and d.exit_dictation
assert f.num == "" and f.cvv == ""
# decline twice -> handoff
f = c.CardFlow(); f.on_agent_text("card number")
for _ in range(2):
    f.on_user_text("5555 5555 5555 0002"); f.on_user_text("July 29"); d = f.on_user_text("456")
assert f.phase == "done" and d.exit_dictation, f.state()
# chat while collecting, restart, too many digits, 15-digit amex needs 4-digit code
f = c.CardFlow(); f.on_agent_text("card number")
d = f.on_user_text("hold on let me find my card"); assert d.respond and "0 digits" in d.hint
f.on_user_text("4111 1111"); d = f.on_user_text("sorry, start again"); assert f.num == "" and d.respond
d = f.on_user_text("1111 1111 1111 1111 1111 1111"); assert d.respond and f.num == ""
f.on_user_text("3714 496353 98431"); assert f.phase == "expiry", f.state()
f.on_user_text("12/29"); d = f.on_user_text("123"); assert not d.respond and d.grace   # amex needs 4
d = f.on_user_text("4"); assert d.respond and f.phase == "slot"
f = c.CardFlow(); f.on_agent_text("card number")
d = f.on_user_text("Right."); assert not d.respond and d.grace, d
d = f.on_user_text("5555 5555 5555 00"); assert d.grace_reset and not d.respond   # 14 digits then silence
# the loop from the field: 12 digits captured, caller then re-reads the whole 16-digit number
f = c.CardFlow(); f.on_agent_text("card number")
d = f.on_user_text("4111 1111 1111"); assert d.grace == 12.0 and "12 digits" in d.grace_hint
d = f.on_user_text("4111 1111 1111 1111"); assert d.respond and f.phase == "expiry", f.state()
f = c.CardFlow(); f.on_agent_text("card number")
f.on_user_text("4111 1111 1111"); d = f.on_user_text("1111"); assert f.phase == "expiry"   # genuine continuation still works
f = c.CardFlow(); f.on_agent_text("card number")
f.on_user_text("4111 1111 11"); d = f.on_user_text("4111 1111 1111 1111"); assert f.phase == "expiry"  # 10 + full re-read
print("FAILURES:", bad); assert bad == 0
print("flow tests passed")
