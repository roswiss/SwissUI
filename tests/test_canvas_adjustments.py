import pytest
from test_canvas_slots import edit, create


def test_corrections_round_trip_and_clear_without_losing_other_paints(edit):
    edit(create("box"), dict(op="paintStack",id="box",opacity=.8,adjustments=[
        dict(type="exposure",amount=-.3),dict(type="levels",black=30,white=201),
        dict(type="curves",channel="blue",points=[[0,0],[.5,.3],[1,1]],
             selection=dict(type="brush",points=[[.2,.3],[.6,.3]],feather=3,invert=True)),
        dict(type="invert",visible=False)]))
    edit(dict(op="paintStack",id="box",blend="multiply"))
    stack=edit.table("stacks")["box"]
    assert stack["opacity"]==.8 and stack["blend"]=="multiply"
    assert stack["adjustments"][2]["selection"]["size"]==.15
    assert stack["adjustments"][1]["gamma"]==1
    assert not stack["adjustments"][3]["visible"]
    edit(dict(op="paintStack",id="box",adjustments=[]))
    assert edit.table("stacks")["box"]=={"opacity":.8,"blend":"multiply"}


@pytest.mark.parametrize("values", [
    {}, [None], [{"type":"custom"}], [{"type":"invert"}]*13, [{"type":"exposure","amount":-4.1}],
    [{"type":"hue","amount":True}], [{"type":"contrast","amount":0,"opacity":1.1}],
    [{"type":"levels","black":25,"white":25}], [{"type":"levels","gamma":0}],
    [{"type":"curves","points":[[0,0],[.2,.9],[.2,.5],[1,1]]}],
    [{"type":"curves","points":[[.4,1],[1,0]]}], [{"type":"grayscale","filter":"url(x)"}],
    *[[dict(type="invert",selection=s)] for s in [
       dict(type="brush",points=[[0,0]],size=0),dict(type="brush",points=[[0,0]]*513),
       dict(type="ellipse",bounds=[.5,.2,.8,.1]),dict(type="lasso",points=[[0,0],[1,1]]),
       dict(type="rectangle",bounds=[0,0,1,1],feather=-1),dict(type="lasso",points=[[-.2,0],[0,0],[1,1]])]]
])
def test_invalid_adjustment_cannot_write(edit,values):
    edit(create("box"), dict(op="paintStack",id="box",adjustments=values),error=True)
